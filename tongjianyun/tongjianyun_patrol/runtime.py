"""Foreground patrol service for deployments where the site's general scheduler is off.

It never enables a global scheduler or dequeues unrelated work. Frappe handles normal
sites through hooks.scheduler_events. Explicit maintenance/pause switches take priority.
"""

import argparse
import signal
import threading

import frappe


def serve_once(site):
    frappe.init(site=site)
    try:
        if any(frappe.conf.get(k) for k in ("maintenance_mode", "disable_scheduler", "pause_scheduler")):
            return
        frappe.connect()
        if frappe.get_system_settings("enable_scheduler"):
            return
        if "tongjianyun" not in frappe.get_installed_apps():
            return
        from . import jobs, setup

        frappe.set_user("Administrator")
        if frappe.db.exists("Scheduled Job Type", dict(method=setup.JOB, stopped=0)):
            jobs.tick()
        # Independent expiry work only. Never start the general scheduler, a camera or a model call.
        from tongjianyun.tongjianyun_visual import jobs as visual

        visual.fallback()
        from tongjianyun.tongjianyun_intelligence import jobs as intelligence

        intelligence.fallback()
    finally:
        frappe.destroy()


def main():
    parser = argparse.ArgumentParser(description="Tongjianyun patrol processing service")
    parser.add_argument("site")
    site = parser.parse_args().site
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    failed = False
    while not stop.is_set():
        try:
            serve_once(site)
            if failed:
                print("Patrol service recovered", flush=True)
            failed = False
        except Exception as err:
            # Do not include exception values, connection details or task payloads.
            if not failed:
                print("Patrol service unavailable:", type(err).__name__, flush=True)
            failed = True
        stop.wait(30)


if __name__ == "__main__":
    main()
