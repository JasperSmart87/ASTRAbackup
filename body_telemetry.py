"""One fresh, compatible renderer supplies the canonical body measurements."""
import threading
import time

MEASUREMENT_VERSION = 6
LEASE_SECONDS = 10
_lock = threading.RLock()
_lease = (None, 0)
# W05: the ownership epoch. It advances every time the body lease passes to a
# different publisher. A command or report stamped with an older epoch cannot
# become canonical under the new owner.
_epoch = 0
_epoch_owner = None


def publisher_id(packet):
    if not isinstance(packet,dict):
        return None
    publisher=packet.get('publisher',{})
    identity=publisher.get('id') if isinstance(publisher,dict) else None
    return identity if isinstance(identity,str) and 1 <= len(identity) <= 80 else None


def record(packet, writer, now=None):
    global _lease
    now=time.monotonic() if now is None else now
    identity=publisher_id(packet)
    schema=packet.get('bodySchema',{}) if isinstance(packet,dict) else {}
    version=schema.get('measurementVersion') if isinstance(schema,dict) else None
    if type(version) is not int or version != MEASUREMENT_VERSION or not isinstance(identity,str) or not 1 <= len(identity) <= 80:
        return None,{'accepted':False,'reason':'reload_required','measurement_version':MEASUREMENT_VERSION}
    # Invalid measurements do not acquire ownership or refresh its lease.
    from interoception import snapshot_is_valid
    if not snapshot_is_valid(packet):
        return None,{'accepted':False,'reason':'invalid_body_snapshot'}
    # W13: a research branch may read and think; it may not own the body.
    try:
        import research
        if not research.is_canonical():
            return None,{'accepted':False,'reason':'research_branch_cannot_own_the_body'}
    except ImportError:
        pass
    with _lock:
        active=owner(now)
        if active is not None and identity != active:
            return None,{'accepted':False,'reason':'another_vessel_is_reporting'}
        state=writer(packet)
        _lease = (identity, now)
        global _epoch, _epoch_owner
        if identity != _epoch_owner:
            _epoch += 1
            _epoch_owner = identity
        admission={'accepted':True,'publisher_id':identity,'measurement_version':version,'ownership_epoch':_epoch}
        # W02: say who produced it and on which clock. An adapter only; a
        # failure here must never refuse a packet the lease already admitted.
        try:
            import evidence_contract
            admission['envelope']=evidence_contract.body_packet_envelope(packet, received_time=time.time())
        except Exception as error:  # noqa: BLE001
            admission['envelope_error']=str(error)[:200]
        return state,admission


def owner(now=None):
    # Read one immutable lease snapshot. This avoids taking the feed lock while
    # a world reader holds its own lock; admitted writes take feed then world.
    identity,seen=_lease
    now=time.monotonic() if now is None else now
    return identity if identity and 0 <= now-seen <= LEASE_SECONDS else None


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


def routed_intents(ops, identity, now=None):
    if not identity or identity != owner(now):
        return []
    # An op stamped with an older epoch was issued to a previous owner, even
    # if that owner has the same publisher id again; it is not re-delivered.
    return [op for op in ops if isinstance(op,dict) and op.get('recipient_publisher')==identity
            and (op.get('ownership_epoch') is None or op.get('ownership_epoch') == _epoch)]


def routed_event(event, identity):
    if event.get('type') not in ('astra-command','astra-intent'):
        return event
    data=event.get('data') or {}
    ops=routed_intents(data.get('ops',data.get('intents',event.get('ops',[]))),identity)
    return {**event,'data':{**data,'ops':ops}} if ops else None
