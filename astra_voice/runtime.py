"""One Discord login, Astra's real conversation, and local CPU speech.

Joining requires an owner command or an explicit native activity choice for a
fresh observed room. Call epochs reject late work after stop/rejoin. Network
verification never needs to activate this entry point.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import secrets
import struct
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from urllib.parse import urlsplit

import discord

import discord_voice_state as state
from . import voice_dir
from .calllog import CallLog
from .addressing import HER
from .consent import clean_name, leave_notice, listening_notice, notice_text, parse_owner_command, usage_text
from .echo import EchoGuard
from .recv import VoiceRecvClient
from .recv.dave_guard import DaveGuard
from .recv.sinks import CallbackSink
from .segment import Segmenter
from .stt import Transcriber
from .tts_source import PLAY_KWARGS, PiperSource, cap_reply, estimate_seconds, warm

MAX_TURN_AGE = 45.0
MAX_PENDING_PER_SPEAKER = 2
DISCONNECT_TIMEOUT = 10.0
PREPARATION_STOP_TIMEOUT = 2.0


class CallVoiceClient(VoiceRecvClient):
    """Keep an active DAVE call from falling back to plaintext on key loss.

    discord.py 2.7.1's packet construction is retained. Capture one session
    and encrypt with it; a changing epoch may lose a frame but never takes
    the inherited plaintext fallback while DAVE is active.
    """
    def _get_voice_packet(self, data):
        connection = self._connection
        version, session = connection.dave_protocol_version, connection.dave_session
        if version:
            if session is None or not session.ready:
                raise discord.ClientException("Voice encryption is not ready; playback stopped")
            data = session.encrypt_opus(data)
        header = bytearray(12)
        header[0], header[1] = 0x80, 0x78
        struct.pack_into('>HII', header, 2, self.sequence, self.timestamp, self.ssrc)
        return getattr(self, '_encrypt_' + self.mode)(header, data)


def local_app_url(value=None):
    value = (value or os.environ.get("ASTRA_APP_URL") or "http://127.0.0.1:5000").rstrip("/")
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    try:
        local = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if (parsed.scheme not in ("http", "https") or not local or parsed.username
            or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("ASTRA_APP_URL must be a local app origin")
    return value


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("local voice endpoint refused a redirect")


def _local_opener():
    # Capability headers and transcripts stay on the validated local origin.
    # Environment proxy settings and redirects cannot move them elsewhere.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def request_turn(url, secret, body):
    """Retry only an explicit busy response, never an ambiguous completed thought."""
    end = time.monotonic() + 15.0
    while True:
        req = urllib.request.Request(local_app_url(url) + "/api/discord/voice/turn",
            data=json.dumps(body, allow_nan=False).encode(),
            headers={"Content-Type": "application/json", "X-Astra-Voice": secret}, method="POST")
        with _local_opener().open(req, timeout=60.0) as response:
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError("voice reply exceeded local response limit")
            result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("invalid local voice reply")
        if result.get("status") != "busy" or time.monotonic() >= end:
            return result
        time.sleep(0.5)


def request_delivery(url, secret, body):
    """Report completed local sending once; server receipt identity is idempotent."""
    req = urllib.request.Request(local_app_url(url) + "/api/discord/voice/delivery",
        data=json.dumps(body, allow_nan=False).encode(),
        headers={"Content-Type": "application/json", "X-Astra-Voice": secret}, method="POST")
    with _local_opener().open(req, timeout=8.0) as response:
        raw = response.read(8193)
    if len(raw) > 8192:
        raise ValueError("playback response exceeded local limit")
    result = json.loads(raw)
    if not isinstance(result, dict) or result.get("accepted") is not True:
        raise ValueError("playback receipt was not accepted")
    return result


class VoiceRuntime:
    def __init__(self, client):
        self.client = client
        self.secret = secrets.token_urlsafe(32)
        self.session_id = secrets.token_hex(16)
        self.owner_id = None
        self.epoch = 0
        self.phase = "idle"
        self.error = ""
        self.vc = self.segmenter = self.transcriber = self.log = None
        self.source = None
        self._synthesizer = None
        self._preparation_worker = None
        self.echo = EchoGuard()
        self.counters = Counter()
        self.loop = None
        self._operation = asyncio.Lock()
        self._queue = asyncio.Queue(maxsize=8)
        self._worker = self._watcher = self._heartbeat = self._joining = None
        self._closing = False
        self._retiring = []
        self._interrupted_sources = set()
        self._queued_by_speaker = Counter()
        self._choice_instance = ''
        self._choice_guild_ids = set()
        self._choice_paused = False
        self._call_source = ''
        self.app_url = local_app_url()

    def configure_choice(self, instance_id, guild_ids):
        """Only the bridge's configured, visible watched guilds are candidates."""
        self._choice_instance = str(instance_id)
        self._choice_guild_ids = {str(value) for value in guild_ids}
        self._publish_room()

    def _room_snapshot(self):
        import discord_voice_choice as choice
        room_name = choice.room_name()
        rooms = []
        for guild in self.client.guilds:
            if str(guild.id) in self._choice_guild_ids:
                rooms.extend(channel for channel in guild.voice_channels
                    if isinstance(channel, discord.VoiceChannel)
                    and ' '.join(str(channel.name).casefold().split()) == ' '.join(room_name.casefold().split()))
        channel = rooms[0] if len(rooms) == 1 else None
        humans = (sorted([{'id':str(member.id), 'display_name':clean_name(member.display_name) or 'user '+str(member.id)}
                         for member in channel.members if not member.bot], key=lambda row:int(row['id']))
                  if channel else [])
        reason = 'available'
        if self._closing:
            reason = 'bridge closing'
        elif self._choice_paused:
            reason = 'owner choice pause'
        elif len(rooms) != 1:
            reason = 'room not found' if not rooms else 'room name is ambiguous'
        elif len(humans) > 64:
            reason = 'room exceeds speaker capacity'
        elif not channel.guild.me:
            reason = 'bot membership unavailable'
        else:
            permissions = channel.permissions_for(channel.guild.me)
            leaving_own_room = bool(self.vc and self.vc.channel is channel and self._call_source == 'astra')
            if not leaving_own_room and not all(getattr(permissions, key, False) for key in ('view_channel','connect','speak','send_messages')):
                reason = 'room permissions unavailable'
        if self.vc and self._call_source == 'owner':
            reason = 'owner call is in progress'
        snapshot = {'schema':'astra.discord-voice-room.v1', 'instance_id':self._choice_instance,
            'pid':os.getpid(), 'observed_at':time.time(), 'guild_id':str(channel.guild.id) if channel else '',
            'channel_id':str(channel.id) if channel else '', 'channel_name':str(channel.name) if channel else room_name,
            'eligible':reason == 'available', 'eligibility_reason':reason, 'humans':humans[:64],
            'connected_channel_id':str(self.vc.channel.id) if self.vc else '',
            'connected_session_id':self.session_id if self.vc else '',
            'connection_source':self._call_source if self.vc else ''}
        return snapshot, channel

    def _publish_room(self):
        if not self._choice_instance:
            return False
        try:
            import discord_voice_choice as choice
            snapshot, _ = self._room_snapshot()
            choice.publish(snapshot)
            return True
        except Exception as exc:
            self.counters['choice_observation_errors'] += 1
            self.error = 'voice room observation: ' + type(exc).__name__
            return False

    def _pause_choices(self):
        """Metadata failure must never prevent the physical owner stop."""
        self._choice_paused = True
        if not self._choice_instance:
            return
        try:
            import discord_voice_choice as choice
            choice.owner_stop()
        except Exception as exc:
            self.counters['choice_control_errors'] += 1
            self.error = 'voice choice pause: ' + type(exc).__name__

    def _resume_choices(self):
        if not self._choice_instance:
            return False
        try:
            import discord_voice_choice as choice
            choice.release_pause(reason='owner resume')
            self._choice_paused = False
            return True
        except Exception as exc:
            self.counters['choice_control_errors'] += 1
            self.error = 'voice choice resume: ' + type(exc).__name__
            return False

    def _choice_valid(self, action, channel):
        """Repeat SDK identity/occupancy/permissions checks after every await."""
        import discord_voice_choice as choice
        if self._closing or self._choice_paused or not choice.action_current(action['action_id'], self._choice_instance):
            return False
        current, observed = self._room_snapshot()
        expected = action['snapshot']
        return (observed is channel and current['eligible']
                and current['guild_id'] == expected['guild_id']
                and current['channel_id'] == expected['channel_id']
                and current['humans'] == expected['humans']
                and current['connected_channel_id'] == expected['connected_channel_id']
                and current['connected_session_id'] == expected['connected_session_id']
                and current['connection_source'] == expected.get('connection_source',''))

    async def _take_choice(self):
        if not self._choice_instance or self._closing or self._choice_paused or (self._joining and not self._joining.done()):
            return
        try:
            import discord_voice_choice as choice
            current, channel = self._room_snapshot()
            action = choice.take_action(self._choice_instance, current)
        except Exception as exc:
            self.counters['choice_execution_errors'] += 1
            self.error = 'voice choice claim: ' + type(exc).__name__
            return
        if action is None:
            return
        self._joining = asyncio.create_task(self._execute_choice(action, channel), name='astra-native-voice-choice')

    async def _execute_choice(self, action, channel):
        import discord_voice_choice as choice
        status, detail = 'failed', 'Voice action did not complete.'
        try:
            if channel is None or not self._choice_valid(action, channel):
                status, detail = 'cancelled', 'Room or native choice changed before execution.'
            elif action['choice'] == 'join':
                if self.vc:
                    status, detail = 'cancelled', 'A voice connection already exists.'
                else:
                    await self.join(channel, channel, None, native_action=action)
                    if (self.vc and self.phase == 'listening' and self.vc.is_connected()
                            and self.vc.is_listening() and self.vc.channel is channel):
                        status, detail = 'completed', 'Joined the chosen room and listening.'
                    elif not choice.action_current(action['action_id'], self._choice_instance):
                        status, detail = 'cancelled', 'Native choice was withdrawn.'
                    else:
                        detail = 'Join failed or stopped; listening was not established.'
                        if _join_fail_reason_on():
                            reason = getattr(self, '_join_fail_reason', '')
                            if not reason:
                                reason = ('join returned without listening (phase=%s, error=%s)'
                                          % (self.phase, self.error or 'none'))
                                _log_join_failure(reason)
                            detail = (detail + ' Reason: ' + ' '.join(reason.split()))[:500]
            elif action['choice'] == 'leave':
                await self.leave('Astra chose to leave')
                if self.vc is None:
                    status, detail = 'completed', 'Left the chosen room and stopped listening.'
                    await self._send(channel, leave_notice('Astra chose to leave'))
                else:
                    detail = 'Disconnect failed; connection retained for retry.'
            else:
                detail = 'Unsupported voice action.'
        except asyncio.CancelledError:
            status, detail = 'cancelled', 'Native voice action was cancelled.'
            raise
        except Exception as exc:
            detail = 'Voice execution failed: ' + type(exc).__name__
            self.counters['choice_execution_errors'] += 1
        finally:
            try:
                choice.finish_action(action['action_id'], status, detail=detail)
                self._publish_room()
            except Exception as exc:
                self.counters['choice_receipt_errors'] += 1
                self.error = 'voice choice receipt: ' + type(exc).__name__
                self.publish()

    async def ready(self):
        self.loop = asyncio.get_running_loop()
        configured = (os.environ.get("ASTRA_VOICE_OWNER_ID") or os.environ.get("ASTRA_DISCORD_OWNER_ID") or "").strip()
        if configured:
            if not configured.isdigit() or not 0 < int(configured) < 2**64:
                self.error = "invalid configured owner account ID"
            else:
                self.owner_id = int(configured)
        elif self.owner_id is None:
            try:
                application = await self.client.application_info()
                team = getattr(application, "team", None)
                self.owner_id = getattr(team, "owner_id", None) if team else getattr(application.owner, "id", None)
            except Exception as exc:
                self.error = "owner lookup: " + type(exc).__name__
        if self._heartbeat is None:
            self._heartbeat = asyncio.create_task(self._beat(), name="astra-voice-heartbeat")
        self.publish()

    def publish(self):
        vc = self.vc
        connected = bool(vc and vc.is_connected())
        listening = bool(connected and vc.is_listening())
        channel = getattr(vc, "channel", None)
        state.write({"secret": self.secret, "session_id": self.session_id,
            "pid": os.getpid(), "ts": time.time(), "phase": self.phase,
            "owner_id": str(self.owner_id) if self.owner_id else None,
            "connected": connected, "listening": listening,
            "speaking": bool(connected and vc.is_playing()),
            "channel": clean_name(getattr(channel, "name", "")),
            "channel_id": str(channel.id) if channel else None,
            "guild_id": str(channel.guild.id) if channel else None,
            "call_id": self.log.call_id if self.log else None,
            "participants": self.log.participants if self.log else {},
            "counters": self.stats(), "error": self.error})

    def stats(self):
        result = dict(self.counters)
        result["turn_queue"] = {"policy": "fifo", "capacity": self._queue.maxsize,
            "per_speaker_capacity": min(MAX_PENDING_PER_SPEAKER, self._queue.maxsize),
            "pending": self._queue.qsize(), "by_speaker": dict(self._queued_by_speaker),
            "interruption": "stop_or_leave_only"}
        result['synthesis_worker_busy'] = self._synthesis_busy()
        result['preparation_worker_busy'] = self._preparation_busy()
        if self.transcriber:
            result["stt"] = self.transcriber.stats()
        if self.segmenter:
            result["segmentation"] = self.segmenter.stats()
        if self.vc and self.vc.guard:
            receive = self.vc.guard.snapshot()
            result["receive"] = {k: receive[k] for k in (
                "totals", "transport", "post_warmup", "window10", "voiced_success_rate",
                "needs_rejoin", "rejoin_reason") if k in receive}
        return result

    async def _beat(self):
        while not self._closing:
            try:
                self.publish()
                if state.take_stop(self.session_id):
                    self._pause_choices()
                    await self.leave("local stop")
                self._publish_room()
                await self._take_choice()
                vc = self.vc
                if vc and self.phase != "failed" and (not vc.is_connected() or not vc.is_listening()
                           or (vc.guard and vc.guard.needs_rejoin)):
                    reason = vc.guard.rejoin_reason if vc.guard and vc.guard.needs_rejoin else "receive disconnected"
                    self.error = str(reason)
                    # Preserve a truthful failure and wait for an explicit owner rejoin.
                    # Repeating a failing join would retain transcripts while appearing healthy.
                    await self.leave("receive failure")
            except Exception as exc:
                self.error = "heartbeat: " + type(exc).__name__
            await asyncio.sleep(1)

    async def message(self, message):
        if getattr(message.author, "bot", False):
            return False
        command = parse_owner_command(message.content, message.author.id, self.owner_id)
        if command is None:
            return False
        if command.action == "help" or command.action == "unknown":
            await self._send(message.channel, usage_text())
        elif not command.allowed:
            await self._send(message.channel, "[voice notice] That control belongs to the bot application's owner.")
        elif command.action == "status":
            await self._send(message.channel, "[voice notice] Astra voice: " + self.phase
                             + ("; " + self.error if self.error else "") + ".")
        elif command.action == 'resume':
            await self._send(message.channel, '[voice notice] Autonomous voice choices resumed; no join was requested.'
                if self._resume_choices() else '[voice notice] Voice choices could not resume; check voice status.')
        elif command.action in ("stop", "leave"):
            self._pause_choices()
            await self.leave("owner stop")
            await self._send(message.channel, leave_notice("owner stop") if self.vc is None else
                '[voice notice] Listening stopped; disconnect failed. The connection is retained for another leave attempt.')
        elif command.action == "join":
            channel = getattr(getattr(message.author, "voice", None), "channel", None)
            if not isinstance(channel, discord.VoiceChannel):
                await self._send(message.channel, "[voice notice] Join a normal voice channel first, then use !voice join.")
            elif self._joining and not self._joining.done():
                await self._send(message.channel, "[voice notice] Voice preparation is already running.")
            else:
                self._resume_choices()
                self._joining = asyncio.create_task(self.join(channel, message.channel, message.author), name="astra-voice-join")
        return True

    async def _send(self, channel, text):
        try:
            await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            self.counters["notice_errors"] += 1
            self.error = "notice: " + type(exc).__name__
            raise

    async def join(self, channel, reply_channel, owner, *, native_action=None):
        if _join_fail_reason_on():
            self._join_fail_reason = ""
        if self._closing:
            self.counters['shutdown_join_refusals'] += 1
            return
        await self.leave("new call")
        if self._closing:
            self.counters['shutdown_join_refusals'] += 1
            return
        if self._operation.locked() or self._preparation_busy() or self._synthesis_busy():
            self.counters['preparation_join_refusals'] += 1
            await self._send(reply_channel, '[voice notice] Previous voice preparation or synthesis is still stopping. Try again after it ends.')
            return
        if self.vc:
            await self._send(reply_channel, "[voice notice] The previous voice connection could not close. Use !voice leave before joining again.")
            return
        epoch = self.epoch
        async with self._operation:
            self.phase, self.error = "preparing", ""
            self.session_id = secrets.token_hex(16)
            self.publish()
            transcriber = segmenter = vc = None
            activated = False
            try:
                if native_action and not self._choice_valid(native_action, channel):
                    return
                import psutil
                from .check import min_free_bytes
                from .recv.apicheck import check_private_apis
                free_now, free_needed = psutil.virtual_memory().available, min_free_bytes(os.environ)
                if free_now < free_needed:
                    if _join_fail_reason_on():
                        self._join_fail_reason = ("RuntimeError: insufficient free RAM for voice: %.2f GB free, %.2f GB required"
                                                  % (free_now / 1024 ** 3, free_needed / 1024 ** 3))
                    raise RuntimeError("insufficient free RAM for voice")
                if not check_private_apis()["ok"]:
                    raise RuntimeError("voice dependency API check failed")
                self._retiring = [t for t in self._retiring if not t.stop(timeout=0)]
                if self._retiring:
                    raise RuntimeError("previous speech decoder is still stopping")
                transcriber = Transcriber(on_transcript=lambda t: self._transcript(epoch, t),
                    names_fn=lambda: self.log.participants.values() if self.log else [],
                    fair_queue=True, on_drop=lambda loss: self._audio_loss(epoch, loss))
                await self._prepare_native(transcriber.start,
                    on_cancelled_complete=lambda: transcriber.stop(timeout=0))
                if epoch != self.epoch or self._closing:
                    return
                await self._prepare_native(warm)
                if epoch != self.epoch or self._closing:
                    return
                if native_action and not self._choice_valid(native_action, channel):
                    return
                # The notice must succeed before listening; the channel's voice text
                # chat makes retention visible to the people whose speech is received.
                names = [clean_name(m.display_name) for m in channel.members if not m.bot]
                await self._send(channel, notice_text(names, getattr(owner,'display_name',None),
                    preparing=True, chosen=bool(native_action)))
                # Sending the notice yields to owner/local stop commands. A
                # revoked join must not open a connection after that await.
                if epoch != self.epoch or self._closing:
                    return
                if native_action and not self._choice_valid(native_action, channel):
                    return
                vc = await channel.connect(cls=CallVoiceClient, self_deaf=False, self_mute=False, timeout=30)
                if epoch != self.epoch or self._closing:
                    return
                if native_action and not self._choice_valid(native_action, channel):
                    return
                self.vc, self.transcriber = vc, transcriber
                self._call_source = 'astra' if native_action else 'owner'
                self.echo = EchoGuard()
                self.log = CallLog(os.path.join(voice_dir(), "calls"), her_id=self.client.user.id, echo_guard=self.echo)
                if not self.log.open_call(channel.guild.id, channel.id, self.owner_id):
                    raise RuntimeError("call transcript log unavailable")
                for member in channel.members:
                    if not member.bot:
                        self.log.participant(member.id, clean_name(member.display_name))
                segmenter = Segmenter(transcriber.submit,
                    on_refusal=lambda loss: self._segment_refusal(epoch, loss))
                self.segmenter = segmenter
                segmenter.start()
                roster = {m.id for m in channel.members if not m.bot}
                guard = DaveGuard.for_voice_client(vc, allow_user=lambda uid: uid in roster)
                def pcm(uid, data):
                    if epoch == self.epoch and uid is not None:
                        segmenter.feed(uid, data.pcm)
                async def speaking(member, *unused):
                    if epoch == self.epoch and member is not None:
                        segmenter.speaking(member.id, True)
                async def stopped(member, *unused):
                    if epoch == self.epoch and member is not None:
                        segmenter.speaking(member.id, False)
                vc.add_listener(speaking, name="on_voice_member_speaking_start")
                vc.add_listener(stopped, name="on_voice_member_speaking_stop")
                self._roster = roster
                vc.listen(CallbackSink(pcm), guard=guard)
                self.phase = "listening"
                await self._send(channel, listening_notice())
                if epoch != self.epoch or self._closing:
                    return
                if native_action:
                    import discord_voice_choice as choice
                    if choice.view()['paused']:
                        return
                self._worker = asyncio.create_task(self._conversation(epoch), name="astra-voice-conversation")
                activated = True
                self.publish()
            except Exception as exc:
                self.error = "join: " + str(exc)[:180]
                self.phase = "failed"
                if vc is self.vc:
                    self.vc = None
                if self.log:
                    self.log.close_call("join failed")
                if _join_fail_reason_on():
                    self._join_fail_reason = (getattr(self, "_join_fail_reason", "")
                                              or type(exc).__name__ + ": " + str(exc)[:300])
                    _log_join_failure(self._join_fail_reason)
                try:
                    await self._send(reply_channel, "[voice notice] Voice could not start: " + type(exc).__name__ + ". Check Astra's voice status.")
                except Exception:
                    pass
            finally:
                if not activated or epoch != self.epoch:
                    try:
                        if segmenter:
                            try:
                                await asyncio.to_thread(segmenter.close)
                            except Exception as exc:
                                self.error = "segmenter: " + type(exc).__name__
                                self.phase = "failed"
                        if transcriber:
                            try:
                                stopped = await asyncio.to_thread(transcriber.stop)
                                # A cancelled cold start can finish after this first
                                # stop. Keep its decoder owned until late cleanup.
                                if not stopped or self._preparation_busy():
                                    self._retiring.append(transcriber)
                            except Exception as exc:
                                self._retiring.append(transcriber)
                                self.error = "decoder: " + type(exc).__name__
                                self.phase = "failed"
                    finally:
                        if vc:
                            try:
                                vc.stop()
                            except Exception as exc:
                                self.counters["stop_errors"] += 1
                                self.error = "transport stop: " + type(exc).__name__
                                self.phase = "failed"
                            if not await self._disconnect(vc):
                                self.vc = vc
                                self.phase = "failed"
                            elif self.vc is vc:
                                self.vc = None
                        if self.vc is None:
                            self._call_source = ''
                            if self.log and self.log.is_open:
                                self.log.close_call('join did not activate')
                            if self.phase == 'preparing' or (self.phase == 'listening' and not activated):
                                self.phase = 'idle'
                self.publish()

    def _preparation_busy(self):
        worker = self._preparation_worker
        if worker is None:
            return False
        if worker.is_alive():
            return True
        self._preparation_worker = None
        return False

    async def _prepare_native(self, call, *, on_cancelled_complete=None):
        """Own an uninterruptible cold load without trapping executor shutdown."""
        if self._preparation_busy():
            raise RuntimeError('previous voice preparation worker is still running')
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        finished, abandoned = threading.Event(), threading.Event()
        cleanup_lock = threading.Lock()
        cleaned = False
        def cleanup_once():
            nonlocal cleaned
            if on_cancelled_complete is None:
                return
            with cleanup_lock:
                if cleaned:
                    return
                cleaned = True
            try:
                on_cancelled_complete()
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    'Discarded voice preparation cleanup failed: %s', type(exc).__name__)
        def complete(result, error):
            if not future.done():
                if error is None:
                    future.set_result(result)
                else:
                    future.set_exception(error)
        def work():
            result = error = None
            try:
                result = call()
            except BaseException as exc:
                error = exc
            finished.set()
            if abandoned.is_set():
                cleanup_once()
            try:
                loop.call_soon_threadsafe(complete, result, error)
            except RuntimeError:
                cleanup_once()  # bridge's loop closed before taking ownership
        worker = threading.Thread(target=work, name='astra-voice-prepare', daemon=True)
        self._preparation_worker = worker
        worker.start()
        try:
            result = await future
        except asyncio.CancelledError:
            abandoned.set()
            # start() resets the decoder's stop flag. Run cleanup only after
            # that native call ends, including cancellation after completion.
            if finished.is_set():
                cleanup_once()
            raise
        # Completion is queued just before the daemon returns. Finish that
        # short tail before submitting the next cold load; this is bounded
        # and happens before a voice transport is opened.
        worker.join(timeout=0.05)
        if worker.is_alive():
            raise RuntimeError('voice preparation worker did not finish')
        return result

    def _transcript(self, epoch, transcript):
        # Called on the STT thread. All call ownership/queue/log mutations are
        # transferred to the event loop; no late callback can create an auto call.
        if self.loop and epoch == self.epoch:
            self.loop.call_soon_threadsafe(self._accept, epoch, transcript)

    def _audio_loss(self, epoch, loss):
        # The decoder reports metadata only; call state belongs to the event loop.
        if self.loop and epoch == self.epoch:
            self.loop.call_soon_threadsafe(self._record_audio_loss, epoch, loss)

    def _record_audio_loss(self, epoch, loss):
        if epoch != self.epoch or not self.log or not self.log.is_open:
            return
        self.counters["audio_queue_losses"] += 1
        self.log.event("audio_queue_loss", **loss)

    def _segment_refusal(self, epoch, loss):
        if self.loop and epoch == self.epoch:
            self.loop.call_soon_threadsafe(self._record_segment_refusal, epoch, loss)

    def _record_segment_refusal(self, epoch, loss):
        if epoch != self.epoch or not self.log or not self.log.is_open:
            return
        self.counters['segmenter_user_refusal_notices'] += 1
        self.log.event('segmenter_user_limit', **loss)

    def _turn_event(self, row, reason):
        if self.log and self.log.is_open:
            self.log.event(reason, user_id=row["user_id"], seq=row["seq"],
                turn_id=str(self.log.call_id) + ":" + str(row["seq"]))

    def _taken(self, row):
        uid = row["user_id"]
        self._queued_by_speaker[uid] -= 1
        if self._queued_by_speaker[uid] <= 0:
            del self._queued_by_speaker[uid]

    def _accept(self, epoch, transcript):
        if epoch != self.epoch or not self.vc or not self.log or not self.log.is_open:
            self.counters["late_transcripts"] += 1
            return
        row = self.log.add(transcript)
        if not row:
            self.counters["log_errors"] += 1
            return
        self.counters["transcripts"] += 1
        if row.get("k") == "echo":
            self.counters["echoes"] += 1
            return
        said = row.get("said_to", {})
        if said.get("who") != HER or said.get("confidence", 0) < 0.5:
            return
        # An admitted person's turn survives later speakers and the model's
        # latency. Only stop/leave/rejoin revokes the whole call. Ordinary speech
        # is not a correction signal and cannot cut somebody else's reply off.
        if time.monotonic() - row["t1"] > MAX_TURN_AGE:
            self.counters["stale_turns"] += 1
            self._turn_event(row, "turn_refused_late_transcript")
            return
        if self._queued_by_speaker[row["user_id"]] >= min(MAX_PENDING_PER_SPEAKER, self._queue.maxsize):
            self.counters["turn_queue_drops"] += 1
            self.counters["turn_queue_refusals"] += 1
            self.counters["speaker_queue_refusals"] += 1
            self._turn_event(row, "addressed_speaker_queue_full")
            return
        if self._queue.full():
            self.counters["turn_queue_drops"] += 1
            self.counters["turn_queue_refusals"] += 1
            self._turn_event(row, "addressed_queue_full")
            return
        self._queue.put_nowait((epoch, row))
        self._queued_by_speaker[row["user_id"]] += 1
        self.counters["turns_queued"] += 1

    async def _conversation(self, epoch):
        while epoch == self.epoch:
            generation, row = await self._queue.get()
            self._taken(row)
            if generation != epoch:
                self.counters["stale_turns"] += 1
                continue
            body = {"session_id": self.session_id, "turn_id": str(self.log.call_id) + ":" + str(row["seq"]),
                "user_id": row["user_id"], "name": row.get("name") or "Discord participant",
                "guild_id": str(self.vc.channel.guild.id), "channel_id": str(self.vc.channel.id),
                "text": row["text"], "said_to": row["said_to"]}
            try:
                result = await asyncio.to_thread(request_turn, self.app_url, self.secret, body)
                if epoch != self.epoch:
                    return
                if result.get('status') == 'already_delivered':
                    self.counters['duplicate_completed_turns'] += 1
                    self._turn_event(row, 'turn_already_delivered')
                    continue
                if result.get("status") != "answered":
                    self.counters["unspoken_turns"] += 1
                    self._turn_event(row, "turn_unanswered")
                    continue
                text = str(result.get("spoken_reply") or cap_reply(str(result.get("reply") or "")))
                if text:
                    await self._speak(epoch, text, row["user_id"], turn_id=body["turn_id"])
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.counters["turn_errors"] += 1
                self.error = "conversation: " + type(exc).__name__
                self._turn_event(row, "turn_failed")

    def _synthesis_busy(self):
        source = self._synthesizer
        if source is None:
            return False
        if not source.join(0):
            return True
        self._synthesizer = None
        return False

    async def _speak(self, epoch, text, to, *, turn_id=None):
        if self._synthesis_busy():
            self.counters['synthesis_worker_refusals'] += 1
            self.error = 'synthesis: previous worker is still stopping'
            if self.log and self.log.is_open:
                self.log.event('synthesis_worker_busy', turn_id=turn_id)
            raise RuntimeError('previous speech synthesizer is still stopping')
        source = PiperSource(text)
        # Native synthesis cannot be killed mid-call. Keep its ownership after
        # a timeout/stop until the thread actually ends; do not launch another.
        self._synthesizer = source
        done = asyncio.Event()
        playback_errors = []
        started = None
        cancelled = False
        # Preparation is owned by the call too. Stop/leave must be able to
        # stop this source while its first frame is still being synthesized.
        self.source = source
        def after(error):
            if error:
                playback_errors.append(type(error).__name__)
            self.loop.call_soon_threadsafe(done.set)
        try:
            if not await asyncio.to_thread(source.wait_ready, 15):
                self.counters["synthesis_errors"] += 1
                self.error = 'synthesis: no audio became ready'
                return
            if epoch != self.epoch or not self.vc or id(source) in self._interrupted_sources:
                return
            started = time.monotonic()
            self.echo.she_spoke(text, started, started + min(10, estimate_seconds(text)))
            self.vc.play(source, after=after, **PLAY_KWARGS)
            await asyncio.wait_for(done.wait(), timeout=30)
        except asyncio.CancelledError:
            cancelled = True
            raise
        finally:
            complete = (not cancelled and done.is_set() and source.frames_read > 0
                        and source.frames_read == source.frames_made
                        and source.finished and not source.error and not playback_errors
                        and id(source) not in self._interrupted_sources)
            self._interrupted_sources.discard(id(source))
            if playback_errors:
                self.counters["playback_errors"] += 1
                self.error = "playback: " + playback_errors[0]
            if self.source is source:
                self.source = None
            source.stop()
            if started is not None and epoch == self.epoch and self.log and source.frames_read:
                self.log.her_line(text, started, time.monotonic(), to,
                                  complete=complete, audio_frames=source.frames_read)
                self.counters["replies_played"] += 1
                if not complete:
                    self.counters["incomplete_playback"] += 1
                elif turn_id:
                    receipt = {"session_id": self.session_id, "turn_id": turn_id,
                        "text": text, "finished": True, "delivery_status": "finished",
                        "audio_frames": source.frames_read, "seconds": source.frames_read * 0.02}
                    try:
                        await asyncio.to_thread(request_delivery, self.app_url, self.secret, receipt)
                        self.counters["playback_receipts"] += 1
                    except Exception as exc:
                        self.counters["playback_receipt_errors"] += 1
                        self.error = "playback receipt: " + type(exc).__name__

    async def voice_state(self, member, before, after):
        self._publish_room()
        if not self.vc or member.bot:
            return
        channel = self.vc.channel
        if before.channel == channel and after.channel != channel:
            self._roster.discard(member.id)
            self.log.leave(member.id)
            if self.segmenter:
                self.segmenter.flush(member.id)
        elif before.channel != channel and after.channel == channel:
            self._roster.add(member.id)
            self.log.participant(member.id, clean_name(member.display_name))

    async def _disconnect(self, vc):
        try:
            await asyncio.wait_for(vc.disconnect(force=True), timeout=DISCONNECT_TIMEOUT)
            return True
        except asyncio.CancelledError:
            self.vc = vc
            self.phase = "failed"
            self.error = "disconnect: cancelled"
            self.counters["disconnect_errors"] += 1
            self.publish()
            raise
        except Exception as exc:
            self.counters["disconnect_errors"] += 1
            self.error = "disconnect: " + type(exc).__name__
            return False

    async def leave(self, why="stop"):
        self.epoch += 1
        self.session_id = secrets.token_hex(16)
        self.phase = "stopping"
        errors = []
        # Stop audio synchronously before waiting for a model loader or decoder.
        # A failed stop still owes us log closure and a disconnect attempt.
        for name, resource in (("source", self.source), ("transport", self.vc)):
            if resource:
                try:
                    resource.stop()
                except Exception as exc:
                    self.counters["stop_errors"] += 1
                    errors.append(name + " stop: " + type(exc).__name__)
        self.publish()
        worker, self._worker = self._worker, None
        if worker and worker is not asyncio.current_task():
            worker.cancel()
        try:
            await asyncio.wait_for(self._operation.acquire(), timeout=PREPARATION_STOP_TIMEOUT)
        except asyncio.TimeoutError:
            # A native cold load may be uninterruptible. Its old epoch cannot
            # connect later, and join refuses another load while it owns this
            # lock. Stop/bridge shutdown still returns within a fixed bound.
            self.counters['preparation_stop_timeouts'] += 1
            self.error = 'voice preparation is still stopping'
            self.phase = 'failed'
            self.publish()
            return
        try:
            vc, segmenter, transcriber = self.vc, self.segmenter, self.transcriber
            call_source = self._call_source
            self.vc = self.segmenter = self.transcriber = self.source = None
            self._call_source = ''
            while not self._queue.empty():
                _, row = self._queue.get_nowait()
                self._taken(row)
                self.counters["turns_cancelled"] += 1
                self._turn_event(row, "turn_cancelled")
            if self.log:
                self.log.event("stop", counters=dict(self.counters))
                self.log.close_call(why)
            try:
                if segmenter:
                    try:
                        await asyncio.to_thread(segmenter.close)
                    except Exception as exc:
                        errors.append("segmenter: " + type(exc).__name__)
                if transcriber:
                    try:
                        if not await asyncio.to_thread(transcriber.stop):
                            self._retiring.append(transcriber)
                    except Exception as exc:
                        self._retiring.append(transcriber)
                        errors.append("decoder: " + type(exc).__name__)
                if vc and not await self._disconnect(vc):
                    # Retain the failed transport for a deliberate retry, and
                    # block another join instead of claiming it disconnected.
                    self.vc = vc
                    self._call_source = call_source
            finally:
                if self.vc is not None:
                    self._call_source = call_source
                if errors:
                    self.error = "; ".join(errors)
                preparation_pending = self._preparation_busy()
                if preparation_pending and not errors:
                    self.error = 'voice preparation is still stopping'
                self.phase = "failed" if errors or self.vc or preparation_pending else "idle"
                self.publish()
        finally:
            self._operation.release()

    async def shutdown(self):
        if self._closing:
            return
        self._closing = True
        self._publish_room()
        await self.leave("bridge shutdown")
        if self._heartbeat and self._heartbeat is not asyncio.current_task():
            self._heartbeat.cancel()
        self.phase = "offline"
        self.publish()


def _join_fail_reason_on():
    """ASTRA_VOICE_JOIN_FAIL_REASON (default 1). At 0 a failed join keeps its
    old generic receipt and writes no [VOICE] line."""
    return os.environ.get("ASTRA_VOICE_JOIN_FAIL_REASON", "1").strip().lower() not in ("0", "off", "no", "false")


def _log_join_failure(reason):
    """One '[VOICE] join failed: <reason>' line in the bridge log. If the bridge
    logger itself fails, the line still goes to the Python logger with why."""
    line = "[VOICE] join failed: " + " ".join(str(reason).split())[:400]
    try:
        import astra_discord
        astra_discord._log(line)
    except Exception as exc:
        logging.getLogger(__name__).warning("%s (bridge log unavailable: %s)", line, type(exc).__name__)


def run():
    from .check import check
    from .lock import lock_path, try_lock, unlock
    from astra_discord import main
    if check([]) != 0:
        return 2
    fd = try_lock(lock_path(voice_dir()))
    if fd is None:
        return 3
    try:
        return main(voice_factory=VoiceRuntime)
    finally:
        unlock(fd)
