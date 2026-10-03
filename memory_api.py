from flask import jsonify, render_template, request
from people_api import blueprint
import memory_catalog as memory


@blueprint.get('/memories')
def memory_page():
    return render_template('memories.html')


@blueprint.get('/api/memories')
def memory_search():
    args=request.args
    rows=memory.search(args.get('q',''),args.get('tag',''),args.get('since'),args.get('until'),
                       args.get('source',''),limit=10,offset=args.get('offset',0),history=args.get('history')=='1')
    return jsonify(memories=[{**r,'text':memory.excerpt(r['text'],args.get('q',''),1200)['text'],
                    'display_text':memory.excerpt(r['display_text'],args.get('q',''),1200)['text'],
                    'payload':None} for r in rows],stats=memory.stats())


@blueprint.get('/api/memories/<identity>')
def memory_read(identity):
    return jsonify(memory.read(identity))


@blueprint.post('/api/memories/<identity>/tags')
def memory_tag(identity):
    return jsonify(memory.tag_memory(identity,request.get_json().get('tags','')))


@blueprint.post('/api/memories/sync')
def memory_sync():
    report=memory.sync()
    report['databases']=memory.sync_databases()
    return jsonify(report=report,stats=memory.stats())
