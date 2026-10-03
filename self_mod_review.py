"""Distinguish diagnostic findings from requests to allow source edits."""
import re
import hashlib


def review_item(text, index):
    text = str(text)
    diagnostic = text.lstrip().startswith('THRESHOLD HER OWN DATA CANNOT DEFEND')
    target = re.search(r'([\w./-]+\.py)\b', text)
    return {'index':index, 'id':hashlib.sha256(text.encode()).hexdigest(),
            'kind':'diagnostic' if diagnostic else 'permission',
            'can_approve':not diagnostic,
            'title':'Measurement needs review' if diagnostic else 'File-edit permission request',
            'next_action':('Review the measurement and its evidence before changing a setting. This is not a permission request.'
                           if diagnostic else 'Review the evidence and exact target file before allowing Astra to edit it.'),
            'target':target[1] if target else '', 'text':text}
