"""Mailbox operations at fixed provider endpoints. Never submit a saved draft by id."""

import base64
import json
from email.message import EmailMessage
from email.policy import SMTP
from urllib.parse import quote

import httpx
import nh3

from reflexio_agent.tools import gmail
from reflexio_agent.tools.calendar_api import GRAPH

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/"
SELECT = "id,subject,sender,toRecipients,receivedDateTime,isRead,isDraft,bodyPreview"
NATIVE_BODY = "Integer 0x1016"  # PidTagNativeBody, MS-OXCMSG 2.2.1.58.2


def content(fields, ms):
    if ms:
        return dict(
            subject=fields["subject"],
            body=dict(contentType="Text", content=fields["body"]),
            toRecipients=[{"emailAddress": {"address": fields["to"]}}],
        )
    message = EmailMessage(policy=SMTP)
    message["To"] = fields["to"]
    message["Subject"] = fields["subject"]
    message.set_content(fields["body"])
    return {"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()}


def outlook(item):
    result = dict(
        id=item["id"],
        subject=item.get("subject", ""),
        sender=(item.get("sender") or {}).get("emailAddress", {}).get("address", ""),
        to=[r["emailAddress"]["address"] for r in item.get("toRecipients", [])],
        date=item.get("receivedDateTime"),
        read=item["isRead"],
        draft=item["isDraft"],
    )
    if "body" not in item:
        return {**result, "preview": item.get("bodyPreview", "")[:300]}
    body = item["body"]["content"]
    return {**result, "body": body[:4000], "truncated": len(body) > 4000}


class Client:
    def __init__(self, provider, token):
        self.token = token
        self.ms = provider == "outlook"
        self.local = provider == "gog"

    def api(self, path, method="GET", *, params=None, body=None, etag=None):
        headers = {"Authorization": "Bearer " + self.token}
        if self.ms:
            headers["Prefer"] = 'outlook.body-content-type="text"'
        if etag:
            headers["If-Match"] = etag
        url = (GRAPH if self.ms else GMAIL) + path
        response = httpx.request(
            method,
            url.removesuffix("/") if not path else url,
            params=params,
            json=body,
            headers=headers,
            timeout=25,
            trust_env=False,
        )
        response.raise_for_status()
        return response.json() if response.content else {}

    def cli(self, *args, body=None):
        return gmail._run("--account=" + self.token, "gmail", *args, body=body)

    def address(self):
        if self.ms:
            user = self.api("", params={"$select": "mail,userPrincipalName"})
            return user.get("mail") or user["userPrincipalName"]
        return self.api("profile")["emailAddress"]

    def search(self, query, drafts, cursor=""):
        if self.ms:
            params = {"$top": "8", "$select": SELECT}
            if not drafts:
                params["$search"] = json.dumps(query, ensure_ascii=False)
            path = "mailFolders/drafts/messages" if drafts else "messages"
            if cursor:
                if not cursor.startswith(GRAPH + path + "?"):
                    raise ValueError("Unexpected Outlook continuation.")
                # Graph requires the original query string, including its opaque skip token.
                page = self.api(cursor.removeprefix(GRAPH))
            else:
                page = self.api(path, params=params)
            return {
                "matches": [outlook(m) for m in page["value"]],
                "next_page": page.get("@odata.nextLink", ""),
            }
        if drafts:
            page = (
                self.cli("drafts", "list", "--max=8", *(["--page=" + cursor] if cursor else []))
                if self.local
                else self.api(
                    "drafts",
                    params={"maxResults": 8, "pageToken": cursor} if cursor else {"maxResults": 8},
                )
            )
            return {
                "matches": [
                    {
                        "id": d["id"],
                        "message_id": d["messageId"] if self.local else d["message"]["id"],
                    }
                    for d in page.get("drafts") or []
                ],
                "next_page": page.get("nextPageToken", ""),
            }
        if self.local:
            page = self.cli(
                "messages",
                "search",
                "--max=8",
                *(["--page=" + cursor] if cursor else []),
                "--",
                query,
            )
            rows = page.get("messages") or []
            matches = [
                {k: m.get(k) for k in ("id", "from", "subject", "date", "labels")} for m in rows
            ]
        else:
            params = {"q": query, "maxResults": 8}
            if cursor:
                params["pageToken"] = cursor
            page = self.api("messages", params=params)
            matches = [{"id": m["id"], **self.summary(m["id"])} for m in page.get("messages", [])]
        return {"matches": matches, "next_page": page.get("nextPageToken", "")}

    def summary(self, mid):
        msg = self.api(
            "messages/" + quote(mid, safe=""),
            params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
        )
        return {
            "labels": msg.get("labelIds", []),
            **{
                h["name"].lower(): h["value"][:300]
                for h in msg["payload"]["headers"]
                if h["name"].lower() in ("from", "subject", "date")
            },
        }

    def read(self, mid, draft):
        uid = quote(mid, safe="")
        if self.ms:
            # Graph converts the response body to the requested representation.
            # Only the native format can establish that replacement is lossless.
            params = (
                {"$expand": f"singleValueExtendedProperties($filter=id eq '{NATIVE_BODY}')"}
                if draft
                else None
            )
            raw = self.api("messages/" + uid, params=params)
            if draft and raw["body"]["contentType"].lower() == "html":
                raw["body"]["content"] = nh3.clean(raw["body"]["content"], tags=set())
            result = outlook(raw)
            if draft != result["draft"]:
                raise ValueError("Choose the correct message or draft.")
            if draft:
                result["editable"] = (
                    any(
                        p["id"].lower() == NATIVE_BODY.lower() and p["value"] == "1"
                        for p in raw.get("singleValueExtendedProperties", [])
                    )
                    and not result["truncated"]
                    and not any(
                        raw.get(k) for k in ("hasAttachments", "ccRecipients", "bccRecipients")
                    )
                )
            return result, raw.get("@odata.etag") or raw["changeKey"]
        if draft:
            if self.local:
                row = self.cli("drafts", "get", mid)
                raw = row.get("draft", row)["message"]
            else:
                raw = self.api("drafts/" + uid)["message"]
        else:
            raw = (
                self.cli("get", mid, "--format=full")["message"]
                if self.local
                else self.api("messages/" + uid)
            )
            if "DRAFT" in raw.get("labelIds", []):
                raise ValueError("Use the draft id from drafts.")
        result = dict(
            gmail._message(raw), id=mid, draft=draft, read="UNREAD" not in raw.get("labelIds", [])
        )
        if draft:
            payload = raw["payload"]
            result["editable"] = (
                not result["truncated"]
                and payload.get("mimeType") == "text/plain"
                and not any(
                    h["name"].lower() in ("cc", "bcc", "in-reply-to", "references", "reply-to")
                    for h in payload["headers"]
                )
            )
        return result, (raw["id"], raw.get("historyId"))

    def write(self, op, mid, fields, version):
        uid = quote(mid, safe="")
        if self.ms:
            endpoint = "messages/" + uid
            if op == "create":
                return self.api("messages", "POST", body=content(fields, True))["id"]
            if op in ("delete", "trash", "archive"):
                return self.api(
                    endpoint + "/move",
                    "POST",
                    body={"destinationId": "archive" if op == "archive" else "deleteditems"},
                    etag=version,
                )["id"]
            else:
                body = content(fields, True) if op == "update" else {"isRead": fields["read"]}
                self.api(endpoint, "PATCH", body=body, etag=version)
        elif op in ("create", "update"):
            if self.local:
                row = self.cli(
                    "drafts",
                    op,
                    *([mid] if mid else []),
                    "--to=" + fields["to"],
                    "--subject=" + fields["subject"],
                    "--body-file=-",
                    body=fields["body"],
                )
                return row.get("draftId") or row.get("id") or row["draft"]["id"]
            return self.api(
                "drafts/" + uid if mid else "drafts",
                "PUT" if mid else "POST",
                body={"message": content(fields, False)},
            )["id"]
        elif op == "delete":
            if self.local:
                self.cli("drafts", "delete", mid, "--force")
            else:
                self.api("drafts/" + uid, "DELETE")
        elif op == "trash":
            if self.local:
                self.cli("trash", mid, "--force")
            else:
                self.api("messages/" + uid + "/trash", "POST")
        else:
            add = op == "mark" and not fields["read"]
            label = "INBOX" if op == "archive" else "UNREAD"
            if self.local:
                self.cli("messages", "modify", mid, ("--add=" if add else "--remove=") + label)
            else:
                self.api(
                    "messages/" + uid + "/modify",
                    "POST",
                    body={"addLabelIds" if add else "removeLabelIds": [label]},
                )

    def submit(self, fields):
        if self.ms:
            self.api("sendMail", "POST", body={"message": content(fields, True)})
            return {"status": "accepted"}
        if self.local:
            receipt = self.cli(
                "send",
                "--to=" + fields["to"],
                "--subject=" + fields["subject"],
                "--body-file=-",
                body=fields["body"],
            )
        else:
            receipt = self.api("messages/send", "POST", body=content(fields, False))
        return {"status": "sent", "thread": receipt["threadId"]}
