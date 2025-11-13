# edificio-login/app/services/ticket_history.py
import os
import json
import datetime as dt
from flask import current_app


def _path():
    inst = getattr(current_app, 'instance_path', None) or current_app.config.get('INSTANCE_PATH')
    if not inst:
        inst = os.path.join(os.path.dirname(current_app.root_path), 'instance')
    return os.path.join(inst, 'ticket_history.json')


def _load():
    p = _path()
    try:
        if not os.path.isdir(os.path.dirname(p)):
            os.makedirs(os.path.dirname(p), exist_ok=True)
        if not os.path.exists(p):
            with open(p, 'w', encoding='utf-8') as f:
                json.dump({}, f, ensure_ascii=False, indent=2)
            return {}
        with open(p, 'r', encoding='utf-8') as f:
            return json.load(f) or {}
    except Exception:
        try:
            current_app.logger.exception('Error loading ticket history file')
        except Exception:
            pass
        return {}


def _save(data):
    p = _path()
    try:
        if not os.path.isdir(os.path.dirname(p)):
            os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        return True
    except Exception:
        try:
            current_app.logger.exception('Error saving ticket history file')
        except Exception:
            pass
        return False


def add_ticket_state_change(ticket_id: int, old_state: str, new_state: str, changed_by_id: int = None, changed_by_username: str = None):
    """Append a state-change event for a ticket.

    Stores timestamps in UTC ISO format.
    """
    try:
        data = _load()
        key = str(ticket_id)
        lst = data.get(key) or []
        evt = {
            'old': old_state or None,
            'new': new_state or None,
            'by_id': int(changed_by_id) if changed_by_id is not None else None,
            'by_username': changed_by_username or None,
            'ts': dt.datetime.utcnow().replace(microsecond=0).isoformat() + 'Z'
        }
        lst.append(evt)
        data[key] = lst
        _save(data)
        return True
    except Exception:
        try:
            current_app.logger.exception('Error adding ticket history event')
        except Exception:
            pass
        return False


def get_ticket_history(ticket_id: int):
    try:
        data = _load()
        key = str(ticket_id)
        lst = data.get(key) or []
        # return in reverse chronological order
        return sorted(lst, key=lambda e: e.get('ts', ''), reverse=True)
    except Exception:
        try:
            current_app.logger.exception('Error reading ticket history')
        except Exception:
            pass
        return []
