"""从已验收 ZIP 和队员补充的材料重建交付包。只在本机运行。"""
import hashlib
import re
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE / "proj7-Dedsec-RC1.zip"
BASE_SHA = "a1474f5a34a62ebc3d6b75f15f502aa3fcf59adaa78b69c1f37be11652ad8456"
ROOT = HERE / "proj7"
REPORT = "docs/contest/proj7-final-report.md"
PDF = "submit/proj7-final/技术报告.pdf"
GUIDE = "submit/proj7-final/guide.html"
EDITABLE = {"README.md", "docs/contest/ai_usage.md", "docs/contest/proj7-prompts.md",
            "docs/contest/评审核对.md", "docs/contest/proj7-recording-script.md",
            "docs/proj7-defense/qa-final.md", REPORT}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def main():
    require(digest(BASE.read_bytes()) == BASE_SHA, "原始 RC1 工程包不匹配，请恢复已验收的 ZIP。")
    with zipfile.ZipFile(BASE) as src:
        manifest = src.read("proj7/SHA256SUMS").decode().splitlines()
        last = dict(row.split("  ", 1)[::-1] for row in
                    (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines())
        hashes = {}
        edited = {}
        for row in manifest:
            old, name = row.split("  ", 1)
            data = (ROOT / name).read_bytes()
            hashes[name] = digest(data)
            if name in (GUIDE, PDF) and hashes[name] != old:
                require(last.get(name) == hashes[name], f"检测到手工修改的生成文件，请保留副本后核对 {name}")
                edited[name] = src.read("proj7/" + name)
            elif hashes[name] != old:
                require(name in EDITABLE, f"冻结文件发生变化，请先核对 {name}")
                edited[name] = data
        require("README.md" in edited, "请先在 proj7/README.md 填入本队视频链接。")
        readme = edited["README.md"].decode("utf-8-sig")
        require(re.search(r"https?://pan\.baidu\.com/(?:s/|share/)[^\s)）]+", readme)
                and "尚未发布队员实录" not in readme, "请核对本队百度网盘链接，并移除旧的未发布说明。")
        require("docs/contest/ai_usage.md" in edited, "请队员核实并更新 docs/contest/ai_usage.md。")
        for name in edited.keys() & EDITABLE:
            require(edited[name].decode("utf-8-sig").strip(), f"文件内容为空 {name}")
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            for script, target in (("guide.py", GUIDE), ("report.py", PDF)):
                if target == PDF and REPORT not in edited:
                    continue
                dest = Path(d) / Path(target).name
                subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "render" / script),
                                str(ROOT), str(dest)], check=True)
                edited[target] = dest.read_bytes()
        for name, data in edited.items():
            hashes[name] = digest(data)
        index = "".join(f"{value}  {name}\n" for name, value in hashes.items()).encode()
        edited["SHA256SUMS"] = index
        hashes["SHA256SUMS"] = digest(index)
        label = datetime.now().strftime("proj7-Dedsec-%Y%m%d-%H%M%S")
        output = HERE / (label + ".zip")
        sidecar = HERE / (label + ".zip.sha256")
        require(not output.exists() and not sidecar.exists(), "同名文件已存在，请稍后重试。")
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            tmp = Path(d) / output.name
            with zipfile.ZipFile(tmp, "x") as dst:
                for info in src.infolist():
                    name = info.filename[6:]
                    data = edited[name] if name in edited else src.read(info)
                    dst.writestr(info, data)
            with zipfile.ZipFile(tmp) as check:
                require(len(check.infolist()) == len(hashes), "文件数量不一致。")
                for name, value in hashes.items():
                    require(digest(check.read("proj7/" + name)) == value, f"回读校验失败 {name}")
            sha = digest(tmp.read_bytes())
            tmp.rename(output)
            sidecar.write_bytes(f"{sha}  {output.name}\n".encode())
            for name in (GUIDE, PDF, "SHA256SUMS"):
                if name in edited:
                    updated = Path(d) / Path(name).name
                    updated.write_bytes(edited[name])
                    updated.replace(ROOT / name)
    print("已核对并更新", ", ".join(edited))
    print("生成", output)
    print("SHA-256", sha)
    print("只打包 RC1 清单中的文件。请人工确认视频可访问及说明真实完整。未联网、未提交。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"未完成打包。{exc}")
