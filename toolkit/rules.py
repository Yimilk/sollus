# -*- coding: utf-8 -*-
"""YAML 规则引擎加载（文档 3.1 / 3.5 / 7-M2）。

规则目录：rules/*.yaml|*.yml；首次运行写入 rules/default.yaml。
规则字段：id / title / severity / action / dedup / silence / explain / when。
when 支持 kind、severity、<field> 精确匹配、<field>_in、<field>_not_in、
<field>_gt、<field>_lt；字段路径支持 proc.* 别名（映射到 actor.*）。
加载失败只记录错误，不阻塞安全中心启动。
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from .audit import BASE_DIR
from .events import SEVERITIES, Rule

RULES_DIR = BASE_DIR / "rules"
DEFAULT_RULES_PATH = RULES_DIR / "default.yaml"

DEFAULT_RULES_YAML = """# sollus安全中心 · 内置规则（Y 可自由增删；重新打开安全中心即生效）
# 字段：when 匹配事件字段；severity: info|low|medium|high|critical；dedup 秒
- id: NET-001
  title: 本机新增监听端口
  when:
    kind: net.port.new
  severity: low
  action: alert
  dedup: 300
  explain: "新监听端口 {target.port}（{actor.name}，PID {actor.pid}）"
- id: NET-002
  title: 高危端口暴露到全网
  when:
    kind: net.port.listen
    data.risk: 高危暴露
  severity: high
  action: alert
  dedup: 300
  explain: "高危服务 {target.port}({data.service}) 监听 {target.ip}：{data.detail}"
- id: NET-003
  title: 默认网关 MAC 变化（疑似 ARP 欺骗）
  when:
    kind: net.arp.gateway_change
  severity: high
  action: alert
  dedup: 3600
  explain: "网关 {target.ip} 的 MAC 变为 {data.mac}，请核对"
- id: NET-004
  title: 异常外联
  when:
    kind: net.connection.new
    actor.name_not_in: [svchost.exe, System, lsass.exe]
    target.port_not_in: [80, 443]
  severity: medium
  action: alert
  dedup: 300
  explain: "进程 {actor.name} 连接 {target.ip}:{target.port}（{data.status}）"
- id: BASE-001
  title: 安全基线偏差
  when:
    kind: baseline.deviation
  severity: medium
  action: alert
  dedup: 600
  explain: "基线项 {data.title}：{data.detail}"
"""


def ensure_default_rules() -> Path:
    """确保默认规则文件存在（只在文件缺失时写）。"""
    RULES_DIR.mkdir(parents=True, exist_ok=True)
    if not DEFAULT_RULES_PATH.exists():
        DEFAULT_RULES_PATH.write_text(DEFAULT_RULES_YAML, encoding="utf-8")
    return DEFAULT_RULES_PATH


def parse_rules(data, *, source: str = "") -> Tuple[List[Rule], List[str]]:
    """把 YAML/JSON 解析结果转成 Rule 列表，返回 (rules, errors)。"""
    errors: List[str] = []
    rules: List[Rule] = []
    if isinstance(data, dict):
        data = data.get("rules") or []
    if data is None:
        return rules, errors
    if not isinstance(data, list):
        return rules, ["%s: 顶层必须是规则列表或 {rules: [...]}" % (source or "yaml")]
    seen = set()
    for i, item in enumerate(data):
        tag = "%s[%d]" % (source or "rules", i)
        try:
            if not isinstance(item, dict):
                raise ValueError("规则必须是映射")
            rid = str(item.get("id") or "").strip()
            if not rid:
                raise ValueError("缺少 id")
            if rid in seen:
                raise ValueError("重复的 id: %s" % rid)
            when = item.get("when")
            if not isinstance(when, dict) or not when:
                raise ValueError("when 必须是非空映射")
            sev = str(item.get("severity", "info")).lower()
            if sev not in SEVERITIES:
                raise ValueError("未知 severity: %s" % sev)
            action = str(item.get("action", "alert")).lower()
            if action not in ("alert", "log"):
                raise ValueError("未知 action: %s" % action)
            rule = Rule(
                rid, when,
                title=str(item.get("title") or rid),
                severity=sev, action=action,
                dedup=int(item.get("dedup") or 0),
                silence=int(item.get("silence") or 0),
                explain=str(item.get("explain") or ""),
            )
            # 提前验证匹配表达式：对空事件调用一次 matches 不应抛异常
            try:
                from .events import make_event
                rule.matches(make_event("__probe__", "info"))
            except Exception as e:
                raise ValueError("when 无效：%s" % e)
            rules.append(rule)
            seen.add(rid)
        except Exception as e:
            errors.append("%s: %s" % (tag, e))
    return rules, errors


def load_rules(paths: Optional[list] = None) -> Tuple[List[Rule], List[str]]:
    """加载规则：paths 为空时读 rules/ 下所有 yaml/yml（必要时创建默认文件）。

    显式传入路径列表时只读这些文件（用于测试/CLI）。
    """
    errors: List[str] = []
    rules: List[Rule] = []
    if paths is None:
        ensure_default_rules()
        files = sorted([p for p in RULES_DIR.iterdir()
                        if p.suffix.lower() in (".yaml", ".yml")])
    else:
        files = [Path(p) for p in paths]
    try:
        import yaml
    except Exception as e:
        return rules, ["缺少 PyYAML：%s" % e]
    seen = set()
    for f in files:
        try:
            raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        except Exception as e:
            errors.append("%s: 解析失败：%s" % (f.name, e))
            continue
        got, errs = parse_rules(raw, source=f.name)
        errors.extend(errs)
        for r in got:
            if r.id in seen:
                errors.append("%s: 重复的 id %s（已跳过）" % (f.name, r.id))
                continue
            rules.append(r)
            seen.add(r.id)
    return rules, errors


def save_rules(rules: List[Rule], path: Optional[str | Path] = None) -> Path:
    """把规则写回 YAML（用于回写/导出；默认覆盖 rules/default.yaml 之外的自定义文件）。"""
    try:
        import yaml
    except Exception as e:
        raise RuntimeError("缺少 PyYAML：%s" % e)
    p = Path(path) if path else RULES_DIR / "custom.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump([r.to_dict() for r in rules], allow_unicode=True,
                          sort_keys=False)
    p.write_text(text, encoding="utf-8")
    return p
