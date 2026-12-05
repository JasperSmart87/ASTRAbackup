"""One fresh, compatible renderer supplies the canonical body measurements."""
import os
import threading
import time

MEASUREMENT_VERSION = 6
# Survive one late interoception beat: the page aborts a hung POST at 25 s.
# A 10 s lease expired during that abort, so body_live went false and world
# commands were refused even though the tab was still ticking.
LEASE_SECONDS = 40
# A second body-role iframe may take over only if the current body driver
# has been silent this long. Viewer panes (rail and others) never enter
# this path and cannot own the lease.
LEASE_YIELD_S = 8
ROLE_BODY = "body"
ROLE_VIEWER = "viewer"
_lock = threading.RLock()
_lease = (None, 0)
# W05: the ownership epoch. It advances every time the body lease passes to a
# different publisher. A command or report stamped with an older epoch cannot
# become canonical under the new owner.
_epoch = 0
_epoch_owner = None
# ASTRA_BODY_LEASE_RELEASE: ids of pages that said they are gone. A report that was already in flight when the
# page went (live 21:36:48: released, then its last report landed and took the lease back) must not reclaim.
_released = []
_RELEASED_KEEP = 32


def publisher_id(packet):
    if not isinstance(packet,dict):
        return None
    publisher=packet.get('publisher',{})
    identity=publisher.get('id') if isinstance(publisher,dict) else None
    return identity if isinstance(identity,str) and 1 <= len(identity) <= 80 else None


def publisher_role(packet):
    if not isinstance(packet, dict):
        return None
    publisher = packet.get('publisher') if isinstance(packet.get('publisher'), dict) else {}
    role = publisher.get('role')
    return role if role in (ROLE_BODY, ROLE_VIEWER) else None


def publisher_build_gen(packet):
    if not isinstance(packet, dict):
        return None
    publisher = packet.get('publisher') if isinstance(packet.get('publisher'), dict) else {}
    for src in (publisher, packet):
        gen = src.get('vessel_build_gen')
        if type(gen) is int:
            return gen
    return None


def serving_vessel_build_gen():
    try:
        import world_state  # noqa: PLC0415
        return int(world_state.SERVING_VESSEL_BUILD_GEN)
    except Exception:
        return None


def is_body_driver_packet(packet):
    """Exactly one driver: the body iframe, identified by role=body plus the serving build gen."""
    if publisher_role(packet) != ROLE_BODY:
        return False
    gen = publisher_build_gen(packet)
    serving = serving_vessel_build_gen()
    if serving is None:
        return True
    return gen == serving


def stamp_serving(admission):
    """Every lease / body_feed reply carries the serving gen so a stale page can reload itself."""
    if not isinstance(admission, dict):
        return admission
    try:
        gen = serving_vessel_build_gen()
        if gen is not None:
            admission['serving_vessel_build_gen'] = int(gen)
    except Exception:
        pass
    return admission


def record(packet, writer, now=None):
    global _lease
    now=time.monotonic() if now is None else now
    identity=publisher_id(packet)
    schema=packet.get('bodySchema',{}) if isinstance(packet,dict) else {}
    version=schema.get('measurementVersion') if isinstance(schema,dict) else None
    if type(version) is not int or version != MEASUREMENT_VERSION or not isinstance(identity,str) or not 1 <= len(identity) <= 80:
        return None,stamp_serving({'accepted':False,'reason':'reload_required','measurement_version':MEASUREMENT_VERSION})
    # Invalid measurements do not acquire ownership or refresh its lease.
    from interoception import snapshot_is_valid
    if not snapshot_is_valid(packet):
        return None,stamp_serving({'accepted':False,'reason':'invalid_body_snapshot'})
    # W13: a research branch may read and think; it may not own the body.
    try:
        import research
        if not research.is_canonical():
            return None,stamp_serving({'accepted':False,'reason':'research_branch_cannot_own_the_body'})
    except ImportError:
        pass
    # Viewer panes (rail, companion, overlay) never claim the vessel lease
    # and never write canonical poses. This removes the another_vessel fight
    # at its root: only a role=body packet of the serving gen may own it.
    if not is_body_driver_packet(packet):
        return None,stamp_serving({'accepted':False,'reason':'viewer_cannot_own_the_body',
                     'publisher_id':identity,'role':publisher_role(packet),
                     'vessel_build_gen':publisher_build_gen(packet)})
    with _lock:
        if identity in _released:
            return None,stamp_serving({'accepted':False,'reason':'publisher_released','publisher_id':identity})
        active=owner(now)
        if active is not None and identity != active:
            _id, seen = _lease
            if _id and 0 <= now - seen <= LEASE_YIELD_S:
                return None,stamp_serving({'accepted':False,'reason':'another_body_driver_is_reporting',
                                           'publisher_id':identity,'owner_id':_id,
                                           'owner_quiet_s':round(now - seen, 1)})
            # The current body driver has been silent long enough for another
            # body-role iframe of the serving gen to take over.
        state=writer(packet)
        _lease = (identity, now)
        global _epoch, _epoch_owner
        if identity != _epoch_owner:
            _epoch += 1
            _epoch_owner = identity
        admission=stamp_serving({'accepted':True,'publisher_id':identity,'measurement_version':version,'ownership_epoch':_epoch})
        # W02: say who produced it and on which clock. An adapter only; a
        # failure here must never refuse a packet the lease already admitted.
        try:
            import evidence_contract
            admission['envelope']=evidence_contract.body_packet_envelope(packet, received_time=time.time())
        except Exception as error:  # noqa: BLE001
            admission['envelope_error']=str(error)[:200]
        return state,admission


def release_on():
    """ASTRA_BODY_LEASE_RELEASE (Wren, 1 Dec 2026; default "1" = on, "0" = as before)."""
    return os.environ.get('ASTRA_BODY_LEASE_RELEASE', '1').strip() != '0'


def release(packet, now=None):
    """The body page that owns the lease says it is going (pagehide: reload, closed tab).

    Live 1 Dec 2026: after every restart the old dashboard's body iframe (still open until its autoreload
    poll, up to 12 s) reclaimed the empty lease; the page that replaced it was then refused as
    another_body_driver_is_reporting until the dead one had been quiet LEASE_YIELD_S, and her body state
    stayed on the dead page's last (view_stale) snapshot meanwhile. A page that says it is gone frees the
    lease at once. Only the current owner can release, and only its own id."""
    global _lease
    identity = publisher_id(packet)
    if not release_on():
        return {'released': False, 'reason': 'off'}
    if identity is None:
        return {'released': False, 'reason': 'no_publisher_id'}
    with _lock:
        if _lease[0] == identity:
            _lease = (None, 0)
            if identity not in _released:
                _released.append(identity)
                del _released[:-_RELEASED_KEEP]
            return {'released': True, 'publisher_id': identity}
    return {'released': False, 'reason': 'not_the_owner', 'publisher_id': identity}


def owner(now=None):
    # Read one immutable lease snapshot. This avoids taking the feed lock while
    # a world reader holds its own lock; admitted writes take feed then world.
    identity,seen=_lease
    now=time.monotonic() if now is None else now
    return identity if identity and 0 <= now-seen <= LEASE_SECONDS else None


def claim_wait_s():
    """How long command/enqueue wait for a fresh publisher before rejecting as not live.
    ASTRA_BODY_CLAIM_WAIT_S, default 4, 0-15."""
    try:
        return max(0.0, min(15.0, float(os.environ.get('ASTRA_BODY_CLAIM_WAIT_S', '4'))))
    except ValueError:
        return 4.0


def wait_for_fresh_claim(timeout_s=None, poll_s=0.2):
    """Wait briefly for a live publisher (fresh LEASE_SECONDS lease). Returns the owner id, or None."""
    timeout_s = claim_wait_s() if timeout_s is None else timeout_s
    if timeout_s <= 0:
        return owner()
    deadline = time.monotonic() + timeout_s
    while True:
        found = owner()
        if found:
            return found
        if time.monotonic() >= deadline:
            return None
        time.sleep(max(0.05, min(1.0, poll_s)))


def record_owned(packet, writer, now=None):
    """World reports cannot acquire or extend the body-feed lease."""
    identity=publisher_id(packet)
    with _lock:
        if not identity or identity != owner(now):
            return None,{'accepted':False,'reason':'active_body_publisher_required'}
        return writer(packet),{'accepted':True,'publisher_id':identity}


def epoch():
    """The current ownership epoch (0 before any body has reported)."""
    return _epoch


def no_body_driver_reason():
    return "The body driver is not live. The command was queued and was not sent to a viewer pane."


def routed_intents(ops, identity, now=None):
    """Deliver intents only to the live body driver. Viewers receive none.
    Ops queued while no driver was live (recipient_publisher is None) are
    handed to the body driver when it appears."""
    if not identity or identity != owner(now):
        return []
    out = []
    for op in ops:
        if not isinstance(op, dict):
            continue
        rec = op.get('recipient_publisher')
        if rec not in (None, "", identity):
            continue
        if rec and op.get('ownership_epoch') is not None and op.get('ownership_epoch') != _epoch:
            continue
        out.append(op)
    return out


def routed_event(event, identity):
    if event.get('type') not in ('astra-command','astra-intent'):
        return event
    data=event.get('data') or {}
    ops=routed_intents(data.get('ops',data.get('intents',event.get('ops',[]))),identity)
    return {**event,'data':{**data,'ops':ops}} if ops else None
