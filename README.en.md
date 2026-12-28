<p align="center">
  <img src="docs/images/overview/tongjianyun.svg" width="100%" alt="童健云 · Tongjianyun">
</p>

<h1 align="center">Tongjianyun · School Food Safety and Nutrition</h1>

<p align="center">
  <a href="license.txt"><img alt="MIT" src="https://img.shields.io/badge/License-MIT-176B45"></a>
  <a href="docs/install.md"><img alt="Frappe 17 development baseline" src="https://img.shields.io/badge/Frappe-17%20dev-2765A6"></a>
  <a href="docs/install.md"><img alt="ERPNext 17 development baseline" src="https://img.shields.io/badge/ERPNext-17%20dev-2765A6"></a>
  <a href="https://github.com/jerry317395616/tongjianyun/actions/workflows/checks.yml?query=branch%3Adevelop"><img src="https://github.com/jerry317395616/tongjianyun/actions/workflows/checks.yml/badge.svg?branch=develop&amp;event=push" alt="CI · develop"></a>
</p>

<p align="center">
  <a href="README.md">简体中文</a> ·
  <a href="https://github.com/jerry317395616/tongjianyun/releases/download/v2.0.1/tongjianyun-canteen-demo.mp4">90-second demo (v2.0.1)</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/features.md">Feature guide</a> ·
  <a href="docs/gallery.md">Screenshots</a> ·
  <a href="docs/marketing/">Brochures (Chinese)</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

**Tongjianyun** is a self-hosted, open-source platform for school meals, food safety and nutrition. Schools plan portions, order ingredients, record deliveries and reconcile costs. Suppliers and families have separate portals. Education authorities can compare schools and follow up on individual records within their assigned scope.

[![Regional dashboard with meal counts, purchasing, sample retention and follow-up for five fictional schools](docs/images/overview/region.png)](docs/gallery.md)

> This guide covers the **`develop` branch**. The [v2.0.1 release](https://github.com/jerry317395616/tongjianyun/releases/tag/v2.0.1) and its video cover an earlier canteen workflow. Screenshots use fictional data. The interface shown and the linked operating guides are in Chinese.

## Follow a meal through the system

In a [one-day exercise](docs/day-in-the-kitchen.md), 30 children attended four meal services. The kitchen received 27.093 kg of ingredients worth CNY 264.52 and used 0.900 kg of flour already in stock. That brought the cost of ingredients consumed to **CNY 269.92** for 120 servings. The receiving total and the daily food cost answer different questions.

```mermaid
flowchart LR
    A[Headcount and portioned menu] --> B{Stock sufficient?}
    B -->|Yes| C[Issue ingredients]
    B -->|Shortfall| D[Request and approve purchase]
    D --> E[Compare quotes and order] --> F[Receive and inspect]
    F --> C
    C --> G[Serve meals and retain samples] --> H[Review daily close]
    F --> I[Reconcile supplier invoices]
```

- **Menu planners and buyers** use class rosters, quantities per portion and available stock to work out what to buy. Nutrition reports flag estimates and gaps.
- **Kitchen and food safety teams** record meals, retained samples, inspections and corrective actions. Reviewers can trace issues back to the underlying records.
- **School leaders and regional supervisors** follow weekly progress and review procurement, stock and expenditure within their authorized scope.

For a smaller, reproducible example, start with the [12-child demo](docs/meal-demo.md) and [menu and nutrition reports](docs/meal-reports.md).

## Eleven modules

| Module and guide | What you can do |
| --- | --- |
| [Meals and canteen](docs/desk-operations.md) | Plan menus, manage procurement and inventory, serve meals and close the day. |
| [School management](docs/school-center.md) | Maintain school records, review assignments and monitor weekly progress. |
| [Mobile workspace](docs/mobile-work.md) | Scan deliveries, capture evidence and process tasks on site. |
| [Supplier collaboration](docs/supplier-center.md) | Quote prices, accept orders, arrange deliveries and reconcile invoices. |
| [Family oversight](docs/family-center.md) | View school-approved information and request a meal visit. |
| [Regional supervision](docs/regional-supervision.md) | Compare schools and inspect authorized stock, purchasing, financial and complaint records. |
| [Canteen dashboard](docs/canteen-cockpit.md) | Display meal and financial totals, device locations and readings on a floor plan or 3D model. |
| [Integrations](docs/dingtalk-school-sync.md) | Map DingTalk departments, staff and classes to local records and review account matches. |
| [AI management](docs/ai-center.md) | Review rule-based findings, track follow-up tasks and open native Frappe Flow when enabled. |
| [AI inspections](docs/ai-patrol.md) | Review findings from authorized images and track corrective action. |
| [Visual verification](docs/ai-visual.md) | Compare meal counts and staff entry records for human review. |

### Mobile workspace

Open `/mobile_work` on your own site. Select a school, canteen and date to see the tasks and tools available to your role.

<p align="center">
  <a href="docs/images/overview/mobile-home.png"><img width="31%" src="docs/images/overview/mobile-home.png" alt="Mobile home"></a>
  <a href="docs/images/overview/mobile-tasks.png"><img width="31%" src="docs/images/overview/mobile-tasks.png" alt="Task inbox"></a>
  <a href="docs/images/overview/mobile-apps.png"><img width="31%" src="docs/images/overview/mobile-apps.png" alt="Apps by category"></a>
</p>

[Desktop and mobile gallery](docs/gallery.md) · [Feature and access guide](docs/features.md) · [Roles and permissions](docs/business-access.md)

## Quick start

The development baseline uses Linux, Python 3.14, Node.js 24, Yarn 1, MariaDB 11.8, Redis and pinned development revisions of Frappe 17 and ERPNext 17. Check the [upstream revisions](scripts/bootstrap-bench.sh) and [installation guide](docs/install.md) first. Use a matching Frappe Education installation for student rosters and the demo.

Run these commands from an existing Bench with ERPNext installed on the target site. Replace `school.example.test` with the site name.

```bash
bench get-app --branch develop https://github.com/jerry317395616/tongjianyun.git
bench --site school.example.test install-app tongjianyun
bench build --app tongjianyun
bench --site school.example.test list-apps
```

Confirm that `tongjianyun` appears in the output. Sign in to Desk again. Open **学校管理中心** to check schools and roles, then **膳食与食堂** to verify canteens, stores and classes.

[Isolated demo setup](docs/install.md#建立可交互的演示站点) · [Backup and upgrade](docs/install.md#升级备份和恢复) · [Operational checks](docs/operations-checks.md)

## Architecture and access

```mermaid
flowchart TB
    A[School and regional workspaces] --> D[Tongjianyun services]
    B[Mobile, family and supplier portals] --> D
    D --> F[Frappe identity, permissions, workflows and queues]
    D --> E[ERPNext items, recipes, stock and accounts]
    D -.-> G[Education terms and rosters]
    D -.-> H[DingTalk and device gateways]
    D -.-> I[Native Flow and optional model services]
```

- Assign access by school, canteen, warehouse and class. The application administrator has business access across schools. Independent reviews still require a separate reviewer.
- Local checks can run without an external model. Review what is shared, the purpose and the budget before enabling external services such as DeepSeek.
- Visual collection is off by default. Check authorization and the scope of capture before enabling it. Staff must review discrepancies. Verification records do not automatically change payroll or attendance.

## Contributing

[Roadmap](docs/roadmap.md) · [Contribution guide](CONTRIBUTING.md) · [CI checks](https://github.com/jerry317395616/tongjianyun/actions/workflows/checks.yml) · [Issues](https://github.com/jerry317395616/tongjianyun/issues)

Describe your revision, role, steps and expected result using fictional records. Keep personal data, photos, credentials and site backups out of public reports. Follow the [security reporting guide](SECURITY.md) for private disclosures.

Original Tongjianyun code is available under the [MIT License](license.txt). See [third-party notices](docs/third-party.md) for upstream applications, dependencies and external materials.
