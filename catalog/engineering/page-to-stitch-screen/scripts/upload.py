#!/usr/bin/env python3
"""Create one Stitch screen from a local HTML file, or replace the HTML of an existing screen.

    python3 upload.py page.html --project <project ID> --title <title>       # new screen
    python3 upload.py page.html --project <project ID> --screen <screen ID>  # replace

After the write it reads the screen again, downloads its HTML and compares the sha256 with the local
file. A screen that already holds the file is not written. Run one upload at a time.

The API key comes from STITCH_API_KEY, else from that name in --env-file (default: ./.env). It is sent
only to stitch.googleapis.com, redirects are refused, and it is never printed.

Prints one JSON line. Exit code: 0 the hashes match, 1 failed or not confirmed, 3 no key.
"""
import argparse
import base64
import hashlib
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

API = "https://stitch.googleapis.com"


class NoKey(Exception):
    pass


class Failed(Exception):
    pass


class RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would send the key header on to the address the redirect names."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Failed(f"HTTP {code}: redirect refused")


def read_key(env_file):
    key = os.environ.get("STITCH_API_KEY", "").strip()
    if not key and env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            found = re.match(r"\s*(?:export\s+)?STITCH_API_KEY\s*=\s*(.*)$", line)
            if found:
                key = found[1].strip().strip("'\"")
    if not key:
        raise NoKey("STITCH_API_KEY is not set")
    return key


class Stitch:
    def __init__(self, key):
        self.key = key
        self.opener = urllib.request.build_opener(RefuseRedirect())

    def post(self, path, body):
        request = urllib.request.Request(API + path, data=json.dumps(body).encode(), method="POST", headers={
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        request.add_unredirected_header("X-Goog-Api-Key", self.key)
        try:
            with self.opener.open(request, timeout=180) as response:
                text = response.read().decode("utf-8")
            if text.lstrip().startswith(("event:", "data:", "id:")):
                text = [line[5:] for line in text.splitlines() if line.startswith("data:")][-1]
            return json.loads(text)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace").replace(self.key, "***")
            raise Failed(f"HTTP {error.code}: {detail[:600]}") from None
        except (OSError, ValueError, IndexError) as error:
            raise Failed(f"no usable answer: {type(error).__name__}: {str(error).replace(self.key, '***')}") from None

    def tool(self, name, arguments):
        answer = self.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {"name": name, "arguments": arguments}})
        result = answer.get("result")
        if not result or result.get("isError"):
            raise Failed(f"{name}: {json.dumps(answer, ensure_ascii=False).replace(self.key, '***')[:600]}")
        if "structuredContent" in result:
            return result["structuredContent"]
        return json.loads("".join(c.get("text", "") for c in result["content"]))

    def stored(self, screen):
        """The HTML file the screen points to now, and the sha256 of its full content."""
        file = self.tool("get_screen", {"name": screen}).get("htmlCode", {}).get("name")
        if not file:
            return None, None
        return file, sha256(self.tool("download_file", {"name": file})["html"].encode("utf-8"))

    def create(self, project, title, html):
        answer = self.post(f"/v1/{project}/screens:batchCreate", {
            "parent": project, "createScreenInstances": True,
            "requests": [{"screen": {
                "title": title, "screenType": "DOCUMENT", "deviceType": "DESKTOP",
                "generatedBy": "UserUploadedHtml", "isCreatedByClient": True,
                "htmlCode": {"fileContentBase64": html, "mimeType": "text/html"}}}]})
        return answer["results"][0]["screen"]["id"]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def upload(stitch, project, html, screen, title, result):
    """Fill `result` step by step, so a later failure still reports a screen that now exists."""
    name = f"{project}/screens/"
    encoded = base64.b64encode(html).decode()
    if screen:
        result["screenId"] = screen
        result["fileId"], stored = stitch.stored(name + screen)
        if stored == result["sha256"]:
            result.update(action="unchanged", verified=True)
            return
        stitch.tool("update_screen", {"name": name + screen, "updateMask": ["html_code"], "htmlCodeBase64": encoded})
        result["action"] = "replaced"
    else:
        result["screenId"] = stitch.create(project, title, encoded)
        result["action"] = "created"
    result["fileId"], stored = stitch.stored(name + result["screenId"])
    result["verified"] = stored == result["sha256"]
    if not result["verified"]:
        raise Failed(f"the stored HTML does not match: sha256 {stored}")


def resource_id(value):
    # The ID becomes part of the request path.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise argparse.ArgumentTypeError("use the bare ID: letters, digits, '_' and '-'")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=pathlib.Path)
    parser.add_argument("--project", required=True, type=resource_id)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--title", help="create a screen with this title")
    target.add_argument("--screen", type=resource_id, help="replace the HTML of this screen")
    parser.add_argument("--env-file", type=pathlib.Path, default=pathlib.Path(".env"))
    args = parser.parse_args(argv)
    html = args.file.read_bytes()
    result = {"file": str(args.file), "bytes": len(html), "sha256": sha256(html), "action": None,
              "screenId": None, "fileId": None, "verified": False}
    code = 0
    try:
        upload(Stitch(read_key(args.env_file)), f"projects/{args.project}", html, args.screen, args.title, result)
    except NoKey as error:
        result["error"], code = str(error), 3
    except Failed as error:
        result["error"], code = str(error), 1
    except (KeyError, IndexError, ValueError) as error:
        result["error"], code = f"unexpected answer: {type(error).__name__}: {error}", 1
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
