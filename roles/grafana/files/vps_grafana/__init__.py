"""Sends alerts, dashboards and checks to Grafana, from the operator's computer (M3, M8).

A program and not a role, because Ansible has no module for alerts, and bin/verify needs the
same comparison: does Grafana still have what this repo says?
"""
