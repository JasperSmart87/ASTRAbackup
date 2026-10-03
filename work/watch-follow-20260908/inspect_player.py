import json, time
from pathlib import Path
import uiautomation as auto
target=auto.ControlFromHandle(724572)
rows=[]; stack=[(target,0)]; deadline=time.monotonic()+20
while stack and len(rows)<700 and time.monotonic()<deadline:
    node,depth=stack.pop()
    rect=node.BoundingRectangle
    rows.append({'depth':depth,'kind':node.ControlTypeName,'name':node.Name,
                 'id':node.AutomationId,'rect':[rect.left,rect.top,rect.right,rect.bottom]})
    if depth<16:
        stack.extend((child,depth+1) for child in reversed(node.GetChildren()))
out=Path(__file__).parent/'player-elements.json'
out.write_text(json.dumps(rows,indent=2),encoding='utf-8')
print(json.dumps({'elements':len(rows),'file':str(out)}))
