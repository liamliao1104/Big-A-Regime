"""飞书推送：自建应用 API、lark-cli、群 Webhook 三种通道。"""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

from big_a_regime.core.config import REPORT_DIR

API = "https://open.feishu.cn/open-apis"


# ============================================================
# 一、发送通道
# ============================================================

class SendError(RuntimeError):
    pass


class ApiSender:
    """自建应用：tenant_access_token + im/v1。本地 Mac 可用"""

    name = "自建应用 API"

    def __init__(self, app_id, app_secret):
        self.app_id, self.app_secret = app_id, app_secret
        self._token = None

    def _http(self):
        try:
            import requests
        except ImportError:
            raise SendError("缺少 requests：uv sync")
        return requests

    def token(self):
        if self._token:
            return self._token
        r = self._http().post(f"{API}/auth/v3/tenant_access_token/internal",
                              json={"app_id": self.app_id,
                                    "app_secret": self.app_secret},
                              timeout=20).json()
        if r.get("code") != 0:
            raise SendError(f"取 tenant_access_token 失败：{r.get('code')} {r.get('msg')}")
        self._token = r["tenant_access_token"]
        return self._token

    def _post(self, path, params=None, body=None):
        r = self._http().post(f"{API}{path}", params=params, json=body,
                              headers={"Authorization": f"Bearer {self.token()}"},
                              timeout=30).json()
        if r.get("code") != 0:
            raise SendError(f"{path} 失败：{r.get('code')} {r.get('msg')}")
        return r.get("data") or {}

    def _upload(self, path, files, data):
        r = self._http().post(f"{API}{path}", files=files, data=data,
                              headers={"Authorization": f"Bearer {self.token()}"},
                              timeout=180).json()
        if r.get("code") != 0:
            raise SendError(f"{path} 上传失败：{r.get('code')} {r.get('msg')}")
        return r.get("data") or {}

    def send_markdown(self, target, md_text):
        body = {"zh_cn": {"content": [[{"tag": "md", "text": md_text}]]}}
        d = self._post("/im/v1/messages", {"receive_id_type": target[0]},
                       {"receive_id": target[1], "msg_type": "post",
                        "content": json.dumps(body, ensure_ascii=False)})
        return d.get("message_id", "")

    def send_image(self, target, png_path):
        with open(png_path, "rb") as f:
            d = self._upload("/im/v1/images", {"image": f}, {"image_type": "message"})
        key = d.get("image_key")
        if not key:
            raise SendError("上传图片未返回 image_key")
        d = self._post("/im/v1/messages", {"receive_id_type": target[0]},
                       {"receive_id": target[1], "msg_type": "image",
                        "content": json.dumps({"image_key": key})})
        return d.get("message_id", "")

    def send_file(self, target, path):
        with open(path, "rb") as f:
            d = self._upload("/im/v1/files", {"file": f},
                             {"file_type": "stream", "file_name": os.path.basename(path)})
        key = d.get("file_key")
        if not key:
            raise SendError("上传文件未返回 file_key")
        d = self._post("/im/v1/messages", {"receive_id_type": target[0]},
                       {"receive_id": target[1], "msg_type": "file",
                        "content": json.dumps({"file_key": key})})
        return d.get("message_id", "")

    def list_chats(self):
        raise SendError("API 模式不支持列群，请直接填 --chat-id（群设置里可复制）")


class CliSender:
    """lark-cli：云主机内置，本地 Mac 一般没有"""

    name = "lark-cli"

    def __init__(self, cli, as_ident, workdir):
        self.cli, self.as_ident, self.cwd = cli, as_ident, workdir

    def _run(self, cmd, dry_run=False):
        if dry_run:
            cmd = cmd + ["--dry-run"]
        r = subprocess.run(cmd, cwd=self.cwd, capture_output=True, text=True)
        if r.returncode != 0:
            raise SendError((r.stderr or r.stdout or "").strip()[:600])
        try:
            return json.loads(r.stdout)
        except json.JSONDecodeError:
            return {"raw": r.stdout}

    def send_markdown(self, target, md_path, dry_run=False, as_file=False):
        base = f"./{os.path.basename(md_path)}"
        flag = "--file" if as_file else "--markdown"
        val = base if as_file else f"@{base}"
        d = self._run([self.cli, "im", "+messages-send", target[0], target[1],
                       flag, val, "--as", self.as_ident], dry_run)
        return "（dry-run）" if dry_run else (d.get("data") or {}).get("message_id", "")

    def send_image(self, target, png_path, dry_run=False):
        d = self._run([self.cli, "im", "+messages-send", target[0], target[1],
                       "--image", f"./{os.path.basename(png_path)}",
                       "--as", self.as_ident], dry_run)
        return "（dry-run）" if dry_run else (d.get("data") or {}).get("message_id", "")

    def send_file(self, target, path, dry_run=False):
        d = self._run([self.cli, "im", "+messages-send", target[0], target[1],
                       "--file", f"./{os.path.basename(path)}",
                       "--as", self.as_ident], dry_run)
        return "（dry-run）" if dry_run else (d.get("data") or {}).get("message_id", "")

    def resolve_chat(self, name):
        d = self._run([self.cli, "im", "+chat-search", "--query", name,
                       "--as", self.as_ident])
        chats = (d.get("data") or {}).get("chats") or []
        if not chats:
            raise SendError(f"没找到名称包含「{name}」的群，或当前账号不在该群")
        if len(chats) > 1:
            listing = "\n".join(f"    {c.get('name')}  {c.get('chat_id')}"
                                for c in chats)
            raise SendError(f"匹配到 {len(chats)} 个群，请改用 --chat-id：\n{listing}")
        return "--chat-id", chats[0]["chat_id"], chats[0].get("name", name)

    def list_chats(self):
        d = self._run([self.cli, "im", "+chat-list", "--types=group",
                       "--as", self.as_ident])
        return [(c.get("name", ""), c.get("chat_id", ""))
                for c in ((d.get("data") or {}).get("chats") or [])]


WEBHOOK_ERR = {
    19001: "Webhook 地址无效，确认整条 URL 复制完整（含 /hook/ 后的 UUID）",
    19021: "消息体为空，检查推的 md 文件是否有内容",
    19024: ('机器人开启了「自定义关键词」安全设置，消息里必须出现关键词。'
            '两条路：① 群设置里把安全设置改成「签名校验」，再加 --secret；'
            '② 用 --keyword 关键词 让脚本自动带上'),
    19025: "服务器 IP 不在白名单，把运行机器的公网 IP 加进去，或改用签名校验",
    9499: "消息内容超过 30KB 上限",
}


class WebhookSender:
    """群自定义机器人：零依赖，只能发文字"""

    name = "群 Webhook"

    def __init__(self, url, secret="", keyword=""):
        self.url = url
        self.secret = secret
        self.keyword = keyword

    def _post(self, payload):
        import requests
        import time as _t
        import hmac as _h
        import hashlib as _hl
        import base64 as _b64
        payload = dict(payload)
        if self.secret:
            ts = str(int(_t.time()))
            key = f"{ts}\n{self.secret}".encode("utf-8")
            sign = _b64.b64encode(_h.new(key, b"", _hl.sha256).digest()).decode()
            payload["timestamp"] = ts
            payload["sign"] = sign
        try:
            r = requests.post(self.url, json=payload, timeout=30).json()
        except Exception as e:                       # noqa: BLE001
            raise SendError(f"webhook 请求失败：{type(e).__name__}: {e}")
        code = r.get("code", r.get("StatusCode", 0))
        if code not in (0, None):
            hint = WEBHOOK_ERR.get(code)
            msg = f"webhook 返回 {code}：{r.get('msg', r)}"
            raise SendError(f"{msg}\n        → {hint}" if hint else msg)
        return ""

    def send_markdown(self, target, md_text):
        title, body_md = split_title(md_text)
        if self.keyword:                      # 关键词模式：塞进标题，不破坏正文排版
            title = f"{self.keyword} {title}".strip() if title else self.keyword
        post = {"zh_cn": {"title": title,
                          "content": [[{"tag": "md", "text": body_md}]]}}
        first = None
        try:
            return self._post({"msg_type": "post", "content": {"post": post}})
        except SendError as e:
            first = e
        # 少数租户不认 md tag，退回纯文本再试一次；仍失败则报最初的错误，便于定位
        plain = (title + "\n\n" + body_md) if title else body_md
        try:
            self._post({"msg_type": "text", "content": {"text": plain}})
            return "（md 渲染失败，已降级为纯文本）"
        except SendError:
            raise first

    def send_image(self, *a, **k):
        raise SendError("Webhook 机器人发不了图片（需要先上传拿 image_key）。"
                        "改用自建应用凭证，或加 --no-image 只推文字")

    def send_file(self, *a, **k):
        raise SendError("Webhook 机器人发不了文件")

    def list_chats(self):
        return []


def split_title(md_text):
    """抽出首个一级标题当消息标题，正文去掉它，避免重复"""
    lines = md_text.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("# "):
            return ln[2:].strip(), "\n".join(lines[:i] + lines[i + 1:]).strip()
    return "", md_text.strip()


# ============================================================
# 二、产物定位
# ============================================================

def locate(outdir, tag):
    if tag:
        md = os.path.join(outdir, f"regime_{tag}.md")
        png = os.path.join(outdir, f"regime_{tag}.png")
        if not os.path.exists(md) and not os.path.exists(png):
            sys.exit(f"[失败] {outdir} 下没有 regime_{tag}.md / .png")
        return (md if os.path.exists(md) else None,
                png if os.path.exists(png) else None, tag)

    found = sorted(glob.glob(os.path.join(outdir, "regime_*.md"))
                   + glob.glob(os.path.join(outdir, "regime_*.png")))
    if not found:
        sys.exit(f"[失败] {outdir} 下没有 regime_*.md / .png，先跑 main.py")
    tag = os.path.basename(found[-1])[len("regime_"):].rsplit(".", 1)[0]
    md = os.path.join(outdir, f"regime_{tag}.md")
    png = os.path.join(outdir, f"regime_{tag}.png")
    return (md if os.path.exists(md) else None,
            png if os.path.exists(png) else None, tag)


# ============================================================
# 三、主流程
# ============================================================

def build_sender(args, outdir):
    # 显式命令行参数最优先，避免被环境里现成的 lark-cli 抢走
    def _hook(url):
        return WebhookSender(url,
                             args.secret or os.getenv("FEISHU_WEBHOOK_SECRET", ""),
                             args.keyword or os.getenv("FEISHU_WEBHOOK_KEYWORD", ""))

    if args.webhook:
        return _hook(args.webhook)
    if args.app_id and args.app_secret:
        return ApiSender(args.app_id, args.app_secret)
    if args.lark_cli:
        return CliSender(args.lark_cli, args.as_ident, outdir)

    app_id = os.getenv("FEISHU_APP_ID", "")
    app_secret = os.getenv("FEISHU_APP_SECRET", "")
    if app_id and app_secret:
        return ApiSender(app_id, app_secret)

    hook = os.getenv("FEISHU_WEBHOOK", "")
    if hook:
        return _hook(hook)

    cli = shutil.which("lark-cli")
    if cli:
        return CliSender(cli, args.as_ident, outdir)

    sys.exit(
        "没有可用的推送通道。三选一：\n"
        "\n"
        "  【A 推荐】飞书自建应用（文字+图片+文件都能发，本地 Mac 可跑）\n"
        "     1. 打开 https://open.feishu.cn → 创建企业自建应用\n"
        "     2. 权限管理开通：im:message:send_as_bot、im:resource\n"
        "     3. 把应用机器人拉进目标群\n"
        "     4. export FEISHU_APP_ID=cli_xxx  FEISHU_APP_SECRET=xxx\n"
        "\n"
        "  【B 零配置】群自定义机器人（只能发文字，发不了图）\n"
        "     群设置 → 群机器人 → 添加机器人 → 自定义机器人 → 复制 Webhook\n"
        "     export FEISHU_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/xxx\n"
        "     python -m big_a_regime.notify.feishu --chat-name 任意 --no-image\n"
        "\n"
        "  【C】lark-cli（仅云主机环境内置，个人 Mac 上不存在）"
    )


def push(args):
    """执行推送，供 CLI main 与 main 编排器共用"""
    outdir = os.path.abspath(args.outdir)
    if not os.path.isdir(outdir):
        sys.exit(f"[失败] 输出目录不存在：{outdir}")

    try:
        sender = build_sender(args, outdir)
        print(f"[通道] {sender.name}")

        if isinstance(sender, WebhookSender):
            # webhook 的 URL 本身已经绑定了群，不需要再指定目标
            target, label = ("webhook", ""), "Webhook 绑定的群"
        elif args.user_id:
            target = ("--user-id" if isinstance(sender, CliSender) else "open_id",
                      args.user_id)
            label = args.user_id
        elif args.chat_id:
            target = ("--chat-id" if isinstance(sender, CliSender) else "chat_id",
                      args.chat_id)
            label = args.chat_id
        elif args.chat_name:
            if isinstance(sender, CliSender):
                flag, cid, cname = sender.resolve_chat(args.chat_name)
                target, label = (flag, cid), f"{cname}（{cid}）"
            elif isinstance(sender, WebhookSender):
                target, label = ("webhook", ""), "Webhook 绑定的群"
            else:
                sys.exit("API 模式无法按群名解析，请改用 --chat-id（群设置里可复制）")
        else:
            chats = sender.list_chats()
            if not chats:
                sys.exit("未指定目标：--chat-name 群名 / --chat-id oc_xxx / --user-id ou_xxx")
            listing = "\n".join(f"    {n}   {cid}" for n, cid in chats)
            sys.exit("未指定推送目标。可见的群：\n" + listing +
                     "\n\n指定方式：--chat-name 群名 / --chat-id oc_xxx")

        md, png, tag = locate(outdir, args.tag)
        if args.no_image:
            png = None
        if png and isinstance(sender, WebhookSender) and not args.no_image:
            print("[提示] Webhook 机器人发不了图片（飞书接口限制），本次只推报告")
            print("       要连图一起推，需改用自建应用凭证（export FEISHU_APP_ID/SECRET）")
            png = None
        if not md and not png:
            sys.exit("[失败] 没有可推送的产物")

        print(f"[目标] {label}")
        print(f"[产物] {os.path.basename(md) if md else '—'}"
              f" + {os.path.basename(png) if png else '—'}")
        if args.dry_run:
            print("[模式] dry-run，不会真的发出去")
            if not isinstance(sender, CliSender):
                print(f"[预览] 将发送 {os.path.basename(md) if md else '—'}"
                      f" 与 {os.path.basename(png) if png else '—'}")
                print("\n预览完成（未发送）")
                return

        if md:
            if isinstance(sender, CliSender):
                mid = sender.send_markdown(target, md, dry_run=args.dry_run,
                                           as_file=args.file_md)
            elif args.file_md and isinstance(sender, ApiSender):
                mid = sender.send_file(target, md)
            else:
                mid = sender.send_markdown(
                    target, open(md, encoding="utf-8").read())
            print(f"[1/2 报告] {'附件' if args.file_md else '正文'} "
                  f"{os.path.basename(md)}  {mid}")
        else:
            print("[1/2 报告] 跳过（没有 md）")

        if png:
            mid = (sender.send_image(target, png, dry_run=args.dry_run)
                   if isinstance(sender, CliSender)
                   else sender.send_image(target, png))
            print(f"[2/2 图]   {os.path.basename(png)}  {mid}")
        else:
            print("[2/2 图]   跳过")

        print(f"\n{'预览完成（未发送）' if args.dry_run else '已推送'}：{tag}")

    except SendError as e:
        sys.exit(f"[失败] {e}")


def main():
    ap = argparse.ArgumentParser(description="把 report/ 下的诊断报告推送到飞书")
    ap.add_argument("--outdir", default=REPORT_DIR)
    ap.add_argument("--tag", default="", help="指定日期，默认取最新一份")
    tgt = ap.add_mutually_exclusive_group(required=False)
    tgt.add_argument("--chat-id", help="群 chat_id（oc_xxx）")
    tgt.add_argument("--chat-name", help="群名称，自动解析 chat_id")
    tgt.add_argument("--user-id", help="私聊对方 open_id（ou_xxx）")
    ap.add_argument("--file-md", action="store_true", help="md 作为附件发送")
    ap.add_argument("--no-image", action="store_true", help="只推报告，不推图")
    ap.add_argument("--as", dest="as_ident", default="user", choices=["user", "bot"],
                    help="lark-cli 模式下的发送身份")
    ap.add_argument("--lark-cli", default=None, help="lark-cli 可执行文件路径")
    ap.add_argument("--app-id", default="")
    ap.add_argument("--app-secret", default="")
    ap.add_argument("--webhook", default="")
    ap.add_argument("--secret", default="",
                    help="群机器人开启「签名校验」时填 secret")
    ap.add_argument("--keyword", default="",
                    help="群机器人开启「自定义关键词」时填关键词，脚本自动带上")
    ap.add_argument("--dry-run", action="store_true", help="只预览，不实际发送")
    args = ap.parse_args()
    push(args)


if __name__ == "__main__":
    main()
