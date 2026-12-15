"""Read-only diagnostics for site administrators. Never return logs, paths or credentials."""
from datetime import timedelta
from pathlib import Path
from time import time


def backup_status(directory, now):
    try:
        files = [p for p in directory.iterdir() if p.name.endswith((".sql", ".sql.gz", ".sql.gz.enc", ".sql.enc"))
                 and not p.is_symlink() and p.is_file() and p.stat().st_size]
        if files:
            age = max(0, int((now - max(p.stat().st_mtime for p in files)) // 3600))
            return ("已发现" if age < 48 else "待核对", f"最近的本地数据库备份约 {age} 小时前更新。请另行验证可恢复性。")
    except OSError:
        pass
    return "待核对", "未检测到可读的本地数据库备份，请核对备份计划和异地存储。"


def can_view():
    import frappe
    from tongjianyun.business_roles import is_app_admin
    return frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles() or is_app_admin()


def snapshot():
    import frappe
    from frappe.utils import now_datetime
    from frappe.utils.scheduler import is_scheduler_inactive, is_scheduler_process_running
    from tongjianyun.canteen_ops import flow_assistant

    frappe.only_for("System Manager")
    rows = []

    def check(title, fn):
        try:
            state, note = fn()
        except Exception:
            state, note = "待核对", "本次未能读取状态，请检查服务或权限。"
        rows.append(dict(title=title, state=state, detail=note))

    def jobs():
        tasks = frappe.get_all("Scheduled Job Type", filters={"method": ["like", "tongjianyun.%"]},
                               fields=["name", "stopped"])
        if not tasks:
            return "待核对", "未找到童健云定时任务，请核对安装情况。"
        failed = frappe.db.count("Scheduled Job Log", filters={"scheduled_job_type": ["in", [r.name for r in tasks]],
            "status": "Failed", "creation": [">=", now_datetime() - timedelta(days=1)]})
        stopped = sum(bool(r.stopped) for r in tasks)
        return ("需关注" if failed or stopped else "正常",
                f"登记 {len(tasks)} 项，停用 {stopped} 项，近 24 小时失败记录 {failed} 条。")

    check("数据库", lambda: ("正常", "当前站点可执行只读查询。") if frappe.db.sql("SELECT 1") else ("待核对", "查询无响应。"))
    check("缓存连接", lambda: ("正常", "缓存服务已响应。") if frappe.cache.ping() else ("待核对", "未收到响应。"))
    check("任务调度", lambda: ("正常", "调度已启用并检测到心跳。")
          if not is_scheduler_inactive(verbose=False) and is_scheduler_process_running()
          else ("待核对", "调度未启用或未检测到心跳。"))
    check("童健云后台任务", jobs)
    check("数据库备份", lambda: backup_status(Path(frappe.get_site_path("private", "backups")), time()))
    check("园务助手", lambda: ("已配置", "本地配置有效，未调用模型。") if flow_assistant._configured()
          else ("未启用", "可继续使用本地数据核对。"))
    return dict(rows=rows, checked_at=str(now_datetime())[:19])
