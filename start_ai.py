# -*- coding: utf-8 -*-
"""统一 AI 启动器：从 ai_config.json 读配置，自动挑选最新模型，启动 llama-server。

用法：
    python start_ai.py            启动（新窗口，常驻）
    python start_ai.py --dry-run  只打印将要执行的命令，不启动
    python start_ai.py --stop     停止当前 8081 上的服务
换模型：把新的 .gguf 丢进 models 目录即可（model=auto 自动选最新）；
        或把 ai_config.json 里的 model 改成具体文件名。
"""
import os
import sys
import json
import glob
import subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(ROOT, "ai_config.json")


def load_cfg():
    with open(CFG_PATH, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def pick_model(cfg, llama_dir):
    models_dir = os.path.join(llama_dir, "models")
    want = str(cfg.get("model") or "auto").strip()
    if want.lower() in ("auto", ""):
        files = glob.glob(os.path.join(models_dir, "*.gguf"))
        if not files:
            raise RuntimeError("models 目录里没有 .gguf 文件：%s" % models_dir)
        latest = max(files, key=os.path.getmtime)
        return latest
    path = os.path.join(models_dir, want)
    if not os.path.isfile(path):
        raise RuntimeError("找不到模型文件：%s" % path)
    return path


def build_cmd(cfg):
    llama_dir = cfg["llama_dir"]
    exe = os.path.join(llama_dir, "llama-server.exe")
    if not os.path.isfile(exe):
        raise RuntimeError("找不到 llama-server.exe：%s" % exe)
    model = pick_model(cfg, llama_dir)
    args = [exe, "-m", model]
    args += str(cfg.get("args", "")).split()
    args += ["--host", cfg.get("host", "127.0.0.1"),
             "--port", str(cfg.get("port", 8081))]
    return args, model


def stop_service(cfg):
    port = str(cfg.get("port", 8081))
    killed = []
    try:
        out = subprocess.check_output(
            ["netstat", "-ano", "-p", "tcp"], text=True, encoding="utf-8", errors="ignore")
        pids = set()
        for line in out.splitlines():
            if (":%s " % port) in line and "LISTENING" in line:
                pids.add(line.split()[-1])
        for pid in pids:
            subprocess.run(["taskkill", "/PID", pid, "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            killed.append(pid)
    except Exception as e:
        print("停止失败：%s" % e)
        return
    print("已停止端口 %s 上的服务：%s" % (port, ", ".join(killed) if killed else "本来就没在跑"))


def main():
    cfg = load_cfg()
    if "--stop" in sys.argv:
        stop_service(cfg)
        return
    args, model = build_cmd(cfg)
    print("模型：%s" % os.path.basename(model))
    print("命令：%s" % subprocess.list2cmdline(args))
    if "--dry-run" in sys.argv:
        return
    # 先停掉旧实例，避免端口占用
    stop_service(cfg)
    flags = subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0
    subprocess.Popen(args, cwd=cfg["llama_dir"], creationflags=flags)
    print("已启动，端口 %s（关掉那个黑窗口即停止）" % cfg.get("port", 8081))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("启动失败：%s" % e)
        sys.exit(1)
