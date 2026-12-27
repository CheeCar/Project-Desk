"""Translate a narrowly supported Codex server request into a single-use UI card."""
from desk_catalog import native as _local_text
import json
import secrets

COMMAND = "item/commandExecution/requestApproval"
FILES = "item/fileChange/requestApproval"
PERMISSION = "item/permissions/requestApproval"
QUESTION = "item/tool/requestUserInput"
KINDS = {COMMAND: _local_text('decisions.labels'), FILES: _local_text('decisions.labels_2'), PERMISSION: _local_text('decisions.labels_3'), QUESTION: _local_text('decisions.labels_4')}


class Decision:
    def __init__(self, message, changes):
        self.request = message["id"]
        self.kind = method = message["method"]
        self.params = p = message["params"]
        self.token = secrets.token_urlsafe(20)
        if method not in KINDS or not p.get("itemId"):
            raise ValueError(_local_text('decisions.init'))
        details = {}
        questions = []
        allow = False
        self.deny = "decline"
        if method == COMMAND:
            for key, label in [("command",_local_text('decisions.init_4')),("cwd",_local_text('decisions.init_5')),("kind",_local_text('decisions.init_6')),
                               ("additionalPermissions",_local_text('decisions.init_7')),("networkApprovalContext",_local_text('decisions.init_8'))]:
                if p.get(key):
                    details[label] = p[key]
            options = p.get("availableDecisions")
            allow = bool(p.get("command") and p.get("cwd") and
                         (options is None or "accept" in options))
            if options is not None and "decline" not in options:
                if "cancel" not in options:
                    raise ValueError(_local_text('decisions.init_9'))
                self.deny = "cancel"
        elif method == FILES:
            if p.get("grantRoot"):
                details[_local_text('decisions.init_10')] = p["grantRoot"]
            if changes:
                details[_local_text('decisions.init_11')] = changes
                allow = True
        elif method == PERMISSION:
            details = {_local_text('decisions.init_5'):p.get("cwd"), _local_text('decisions.init_12'):p.get("permissions")}
            permissions = p.get("permissions") or {}
            allow = bool(p.get("cwd") and permissions) and set(permissions) <= {"fileSystem","network"}
        else:
            questions = p.get("questions", [])
            if not questions or any(q.get("isSecret") or not q.get("id") or not q.get("question") for q in questions):
                raise ValueError(_local_text('decisions.init_13'))
        if p.get("environmentId"):
            details[_local_text('decisions.init_2')] = p["environmentId"]
        if len(json.dumps([details,questions,p.get("reason")], ensure_ascii=False)) > 64000:
            raise ValueError(_local_text('decisions.init_3'))
        self.card = dict(key=self.token, title=KINDS[method], reason=p.get("reason"),
                         details=details, questions=questions, allow=allow,
                         cancel=self.deny=="cancel", scope="turn" if method==PERMISSION else "once")

    def response(self, action, answers):
        if self.kind == QUESTION:
            if action != "answer" or not isinstance(answers,dict):
                raise ValueError(_local_text('decisions.response_2'))
            values = {}
            for q in self.card["questions"]:
                value = answers.get(q["id"])
                if not isinstance(value,str) or not value.strip() or len(value)>2000:
                    raise ValueError(_local_text('decisions.response_2'))
                values[q["id"]] = {"answers":[value.strip()]}
            return dict(answers=values)
        if action not in ("allow","deny") or (action=="allow" and not self.card["allow"]):
            raise ValueError(_local_text('decisions.response'))
        if self.kind == PERMISSION:
            return dict(permissions=self.params["permissions"] if action=="allow" else {},scope="turn")
        return dict(decision="accept" if action=="allow" else self.deny)

