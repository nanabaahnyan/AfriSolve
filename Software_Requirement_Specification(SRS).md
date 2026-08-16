# Software Requirement Specification (SRS) for AfriSolve Hub

### Connecting Problem Posters with Skilled Developers across Ghana

<b>Version:</b> <del>1.0</del> <ins>2.0 (Implementation Update)</ins> <br>
<b>Date:</b> <del>June 15, 2026</del> <ins>August 12, 2026</ins><br>
<b>Github Repository link: </b> https://github.com/nanabaahnyan/AfriSolve/blob/main/Software_Requirement_Specification(SRS).md <br>

> **Document Revision Notice (added in v2.0):** This document is a **redline**, not a rewrite. Every word of the original v1.0 specification is preserved exactly where it was. Text shown with a strikethrough (`~~like this~~` / <del>like this</del>) is the **original requirement that was superseded** during implementation. Text shown underlined (<ins>like this</ins>) is **what was actually built instead**. Immediately after most subsections you will find a short, clearly labeled **"Implementation Update"** note explaining what changed and why, or confirming "No changes — implemented as specified" where the original requirement held up exactly as written. A new **Section 8, Implementation Summary**, at the end of the document lists everything that was built beyond the original scope (GitHub repository sync, the analytics dashboard, custom admin tooling, live search, the icon system, and the professional email format) — capabilities the original v1.0 SRS did not anticipate.

## Group Members
| S/N            | Name                 | Index Number         |      
|----------------|----------------------|----------------------|
| 1              | Ezekiel Baah         | 5231570002           |
| 2              | Emmanuel Awuet Awuku | 5231570024           |

## Table of Contents
1. Introduction
    * 1.1 Purpose
    * 1.2 Glossary and Document Conventions
    * 1.3 Intended Audience
    * 1.4 Project Scope
    * 1.5 References
2. Overall Description
    * 2.1 Product Perspective
    * 2.2 Product Functions
    * 2.3 User Classes and Characteristics
    * 2.4 Operating Environment
    * 2.5 Design and Implementation Constraints
    * 2.6 Assumptions and Dependencies
3. System Features and Functional Requirements
    * 3.1 User Management and Ghana Card Verification
    * 3.2 Problem Management Lifecycle
    * 3.3 Developer and Team Management
    * 3.4 Project Cost Assessment and Escrow Down Payment (Paystack).
    * 3.5 Progress Tracking (0% - 100% Milestones).
    * 3.6 Per-Problem Real-Time Chat System
    * 3.7 Notification System
    * 3.8 Admin Dashboard and Escrow Management
4. External Interface Requirements
    * 4.1 User Interfaces
    * 4.2 Payment Interface (Paystack).
    * 4.3 File Storage Interface
5. Non-Functional Requirements
    * 5.1 Performance
    * 5.2 Security & Data Privacy
    * 5.3 Reliability & Availability
    * 5.4 Usability & Accessibility
    * 5.5 Legal & Compliance (Ghana)
6. Other Requirements (Training, Future APIs)
7. Context Diagram
8. <ins>Implementation Summary (new in v2.0)</ins>
<br><br>

## 1. Introduction
### 1.1 Purpose
This SRS defines the functional and non-functional requirements for AfriSolve Hub, a web-based marketplace that connects Ghanaians with everyday problems to skilled developers who build software solutions. The platform manages problem submission, developer/team selection, financial commitment via a ~~20% down payment escrow model~~ <ins>poster-funded 70%/100% upfront escrow model, released per milestone</ins> (Paystack), progress tracking, and solution handover.

### 1.2 Glossary and Document Conventions
| Term            | Definition                     |
|----------------|----------------------------------|
| ~~Ghana Card~~         | ~~National ID card of Ghana, used for KYC.~~ <br>**[REMOVED — see 3.1 Implementation Update]** |
| Escrow         | Third-party holding of funds (platform-managed) until conditions met. |
| ~~Down Payment (20%)~~         | ~~20% of total project cost paid by each party before work starts.~~ |
| <ins>Escrow Deposit (70%/100%)</ins> | <ins>70% or 100% of the agreed project cost, paid upfront by the **poster only**. The developer/team pays nothing upfront.</ins> |
| Forfeiture         | Loss of ~~down payment~~ <ins>the escrow's remaining undisbursed balance</ins> due to quitting/abandonment. |
| Django Channels         | Django extension for WebSockets (real-time chat). |
| <ins>Milestone</ins> | <ins>An admin-defined, percentage-weighted checkpoint on a project (weights across a project sum to ≤100%). Submitting and confirming milestones drives both progress tracking and proportional escrow release.</ins> |
| <ins>GitHub Fork Sync</ins> | <ins>An automatic background task that forks a developer's submitted GitHub repository into the platform's admin GitHub account when a milestone is confirmed.</ins> |
| <ins>is_verified</ins> | <ins>Boolean flag on a user account, set to True once the user clicks their emailed verification link. Replaces the old Ghana Card "Pending Verification" admin-approval flag.</ins> |
| <ins>Celery / Redis (or Memurai on Windows)</ins> | <ins>Background task queue and its message broker, used for the GitHub fork-sync task and the weekly team-invitation-expiry sweep.</ins> |


The document follow these conventions

| Term           | Description                     |
|----------------|---------------------------------|
| SHALL          | Mandatory requirement           |
| SHOULD         | Recommended                     |
| MAY            | Optional for future scalability |

Requirements are characterized as follows:

| Requirement Number | Description                  |
|----------------|----------------------------------|
| FR-XX          | Functional requirement           |
| NFR-XX         | Non-Functional requirement       |

### 1.3 Intended Audience
| Stakeholder    | Role                                                                      |
|----------------|---------------------------------------------------------------------------|
| Panelist       |   Officials who will review and approve<br>the requirements               |
| Developer (Individual)      | Skilled programmers seeking real-world projects, portfolio building,<br> and income through partnership.                        |
| Problem Poster | Individuals, small businesses, researchers, or community groups who submit problems. |
| Development Team | Groups of developers  who apply together. They value<br>collaboration and shared credit. |
| Platform Owner / Investor | Funds, build, and serve as the administrators of the<br>platform and expects sustainability through escrow fees and future monetization. |
| Paystack (Payment Partner) | External stakeholder that processes down payments, holds escrow funds,<br>and enables transfers. |
| <ins>AbstractAPI (Email Reputation Partner)</ins> | <ins>External stakeholder queried at registration to flag undeliverable/disposable email addresses; failures soft-fail open so a third-party outage never blocks signup.</ins> |
| <ins>GitHub (Repository Hosting Partner)</ins> | <ins>External stakeholder whose REST API is used to fork a developer's project repository into the platform's admin GitHub account on milestone confirmation.</ins> |

**Implementation Update (1.3):** No stakeholders were removed; two new external stakeholders (AbstractAPI, GitHub) were added because they didn't exist in the original design.

### 1.4 Project Scope
#### In Scope:
* ~~User registration with mandatory Ghana Card upload and admin verification.~~
* <ins>User registration with email, password, and role — ownership of the email address is confirmed via a signed, time-limited (24-hour) verification link. No ID document is collected or reviewed by an admin.</ins>
* Problem posting by verified users (title, description, category, attachments).
* Public "Open Problems" board.
* Developer/Team application to problems.
* Admin approval workflow for developer assignments.
* Project Cost Assessment (poster & developer mutually agree on total cost).
* ~~Escrow Down Payment: 20% from poster + 20% from developer via Paystack.~~
* <ins>Escrow Deposit: the poster funds 70% or 100% of the admin-agreed project cost upfront via Paystack. The developer/team pays nothing upfront. Funds release automatically and proportionally as each admin-defined milestone is confirmed.</ins>
* ~~Progress tracking: 0%, 30%, 50%, 80%, 100% with notes.~~
* <ins>Progress tracking via admin-defined, percentage-weighted Milestones. Each milestone submission requires a GitHub repository link (validated format, collected once and reused), an optional note, and an optional file attachment. Confirming a milestone triggers both its proportional escrow release and an automatic GitHub fork-sync of the project repository.</ins>
* Per-problem real-time chat (Poster, Developer/Team, Admin).
* ~~Forfeiture logic: If either party quits, their 20% transfers to the other party.~~
* <ins>Forfeiture logic: if either party quits, an admin manually releases the escrow's remaining undisbursed balance (not a fixed percentage) to the other party.</ins>
* Admin dashboard: User/problem/escrow/chat oversight. <ins>— implemented as dedicated Manage Users / Manage Problems / Manage Teams / Manage Escrows pages (soft-delete, live AJAX search & filtering), a GitHub Sync Status page, and a real-time analytics dashboard, all reachable from a persistent admin sidebar section.</ins>
* <ins>**(New)** Team formation is invite-only: a team cannot be created with zero invited members, invites are sent as signed emailed links with Accept/Decline buttons plus an in-app notification, and the team becomes "active" automatically on its first accepted invite — there is no separate admin approval step for team *formation* (admin approval still gates problem *applications*, see 3.3).</ins>

#### Out of Scope
* Mobile native app (Flutter/React Native).
* ~~Automated Ghana Card verification via NIA API.~~ <ins>N/A — moot; Ghana Card KYC was removed from scope entirely and replaced by self-service email verification.</ins>
* Public API for external problem sources.
* Advanced dispute resolution automation.

**Implementation Update (1.4):** The single biggest scope change in the whole project was replacing Ghana Card KYC with email verification, and replacing the symmetric 20%/20% deposit model with a poster-only 70%/100% deposit released per milestone rather than only at 100% sign-off. Both are detailed fully in sections 3.1 and 3.4.

### 1.5 References
* AfriSolve Hub Project Plan - [Afrisolve Hub Project Plan](AfriSolve_Hub_Project_Plan.pdf)
* Paystack API Documentation - https://paystack.com/docs
* Django Documentation – https://docs.djangoproject.com
* Django Channels Documentation – WebSockets (https://channels.readthedocs.io)
* Cloudinary API Documentation - https://cloudinary.com/documentation
* WeasyPrint Documentation - https://weasyprint.org
* <ins>GitHub REST API Documentation – https://docs.github.com/en/rest (used for the milestone repository fork-sync)</ins>
* <ins>AbstractAPI Email Validation Documentation – https://www.abstractapi.com/api/email-verification-validation-api</ins>
* <ins>Celery Documentation – https://docs.celeryq.dev (background task queue for GitHub sync and invite expiry)</ins>
* <ins>Lucide Icon Library – https://lucide.dev (self-hosted, replaced hand-rolled SVGs/emoji)</ins>
* <ins>Chart.js Documentation – https://www.chartjs.org (self-hosted, powers the admin analytics dashboard)</ins>
* <ins>django-environ Documentation – https://django-environ.readthedocs.io (.env-based configuration)</ins>

## 2. Overall Description
### 2.1 Product Perspective
AfriSolve Hub is a standalone web application built on Python Django (backend + templating frontend). It integrates with:
* Paystack for payments, escrow, and transfers.
* ~~Cloudinary Spaces~~ <ins>Cloudinary (via the `cloudinary` and `django-cloudinary-storage` packages)</ins> for file storage (~~Ghana Card images~~<ins>profile images, milestone attachments</ins>, problem attachments).
* <ins>**(New)** GitHub's REST API, for forking a project's repository into the platform's admin GitHub account on milestone confirmation.</ins>
* <ins>**(New)** AbstractAPI, for a soft-fail email-deliverability check at registration.</ins>
* <ins>**(New)** Gmail SMTP, for real transactional email delivery (verification links, team invites, and general notifications) — the console/dev backend is used automatically only when no SMTP host is configured in a DEBUG environment.</ins>
* <ins>**(New)** Redis (or Memurai on Windows) as the Django Channels layer backend and the Celery broker, with graceful in-process degradation if unreachable rather than a hard failure.</ins>

### 2.2 Product Functions (High-Level)
1. ~~Verified Identity: Ghana Card-based registration.~~ <ins>Verified Identity: email-link verification — no ID document is collected.</ins>
2. Problem Marketplace: Post, browse, apply, assign.
3. ~~Financial Commitment: 20/20 down payment escrow.~~ <ins>Financial Commitment: poster-funded 70%/100% escrow, released automatically and proportionally per confirmed milestone.</ins>
4. Team Formation: Developers can create teams and apply as a unit. <ins>(invite-only, activates on first accepted invite, no admin approval step)</ins>
5. Progress & Chat: ~~Milestone tracking~~ <ins>Admin-defined weighted milestone tracking</ins> + real-time per-problem chat.
6. Admin Control: Escrow release, forfeiture, dispute resolution. <ins>Plus: dedicated CRUD tooling for Users/Problems/Teams/Escrows, GitHub sync monitoring, and a live analytics dashboard.</ins>
7. <ins>**(New)** GitHub Integration: developer-submitted repository links are automatically forked into the platform's GitHub account the moment their milestone is confirmed.</ins>
8. <ins>**(New)** Analytics: a real-time, date-range-filterable admin dashboard (Chart.js) covering user growth, problems posted vs. resolved, and escrow volume.</ins>

### 2.3 User Classes and Characteristics
| User Class     | Description                     | Needs                 |
|----------------|---------------------------------|------------------------------------------------|
| Problem Poster | Individual, business, or researcher<br>with a real-world problem.| Post problems, assess cost,<br>~~pay 20%~~<ins>pay the 70%/100% deposit</ins>, monitor progress, chat with dev.|
| Developer      | Skilled developer building portfolio/income. | Browse problems, apply, accept terms, ~~pay 20%~~<ins>pay nothing upfront</ins>, update progress<ins> via milestones</ins>.|
| Team Leader    | Developer who creates a team. | Invite members, apply as team, manage progress, ~~pay team's 20%~~<ins>the team pays nothing upfront — the poster funds the escrow</ins>. |
| Team Member    | 	Developer invited to a team. | View assigned problem, chat, upload files. |
| Admin          | Platform operator. | ~~Verify Ghana Cards,~~ <ins>Review submitted milestones,</ins> approve developer assignments,<br>manage escrow<ins> proposals & forfeiture payouts</ins>, resolve disputes, view all chats. |

**Implementation Update (2.3):** The Admin's Ghana-Card-verification duty is gone entirely — verification is now fully self-service for the user. Admins gained a new duty instead: proposing the escrow terms and reviewing/confirming submitted milestones (which is also what triggers payment release), since that responsibility didn't exist in the original 20/20 model.

### 2.4 Operating Environment
* Web: Modern browsers (Chrome, Firefox, Safari, Edge) on desktop and mobile.
* Responsive: Works on smartphones, computers, and tablets.
* Connectivity: Works on low-bandwidth connections (progressive enhancement).
* Hosting: Render (Django + PostgreSQL + Redis).
* <ins>**(New)** Background Processing: a Celery worker plus Celery beat process, using the same Redis instance as the Channels layer, run alongside the web process for the GitHub fork-sync task and the weekly team-invitation-expiry sweep.</ins>

### 2.5 Design and Implementation Constraints
* Must use Django templating engine.
* Must integrate Paystack for all monetary transactions.
* ~~Must encrypt Ghana Card images and numbers at rest.~~ <ins>N/A — removed along with Ghana Card KYC; no identity documents are collected or stored at all.</ins>
* Must support Ghana Cedis (GHS) only.
* ~~Must have admin-mediated escrow release always.~~ <ins>Escrow release is milestone-driven: it happens automatically the moment the poster (or an admin) confirms a submitted milestone. Admin mediation is reserved specifically for forfeiture/dispute payouts (FR-43), not routine releases.</ins>
* <ins>**(New)** Must load all secrets/config through `django-environ` from a `.env` file — no hardcoded fallback values remain for `SECRET_KEY` or `DB_PASSWORD`.</ins>

### 2.6 Assumptions and Dependencies
* Paystack account is active and supports Transfers API and webhooks.
* ~~Admins are available to verify Ghana Cards within 24-48 hours.~~ <ins>N/A — no admin verification step remains. The emailed verification link simply self-expires after 24 hours if unused, and the user can request a new one (rate-limited to once per 5 minutes).</ins>
* ~~Ghana Card images are legible and provided by users.~~ <ins>N/A — removed.</ins>
* ~~Both parties understand the 20% forfeiture terms before paying.~~ <ins>Both parties digitally agree (a checkbox, FR-25) to the downloadable PDF Project Agreement — which reflects the actual 70%/100% funding split and remaining-balance forfeiture terms — before the poster is permitted to pay.</ins>
* <ins>**(New)** A configured GitHub personal access token (`GITHUB_ADMIN_TOKEN`) with fork permission on the platform's GitHub account (`GITHUB_ADMIN_ACCOUNT`) is required for the milestone GitHub sync to succeed. A missing token, a private/inaccessible repo, or a GitHub rate limit all fail gracefully — the sync is marked "failed" with a stored reason, and milestone confirmation itself is never blocked.</ins>

## 3. System Features and Functional Requirements
### 3.1 ~~User Management and Ghana Card Verification~~ <ins>User Management and Email Verification</ins>
| ID             | Requirement                      |
|----------------|----------------------------------|
| FR-01          | The system SHALL allow users to register with email,<br>password, and role (Poster, Developer). |
| ~~FR-02~~          | ~~The system SHALL require Ghana Card number (format GHA-XXXXXXXXX-X)<br>and a photo upload of the front of the card during registration.~~ |
| ~~FR-03~~          | ~~The system SHALL store Ghana Card number and image<br>encrypted with access restricted to admins.~~ |
| ~~FR-04~~          | ~~The system SHALL set new accounts to "Pending<br>Verification" until an admin approves the Ghana Card.~~ |
| FR-05          | The system SHALL prohibit ~~pending~~<ins>unverified</ins> users from posting<br>problems or applying for projects<ins>, or from creating/joining teams (verified staff/admin exempt)</ins>. |
| FR-06          | The system SHALL display a "Verified" badge on profiles of<br>approved users. |
| ~~FR-07~~          | ~~The system SHALL allow admins to reject a Ghana Card<br>submission with a reason (e.g., illegible).~~ |
| ~~FR-08~~          | 	~~The system SHALL prevent duplicate registrations using the<br>same Ghana Card number.~~ |

**Implementation Update (3.1):** Ghana Card KYC (FR-02, FR-03, FR-04, FR-07, FR-08) was removed in full and replaced with the following actually-implemented requirements:
| ID (revised) | As Implemented |
|---|---|
| FR-02 (revised) | The system SHALL send a signed, time-limited (24-hour) email verification link immediately upon registration, and log the new user in automatically without requiring any ID/document upload. |
| FR-03 (revised) | The system SHALL store only a boolean `is_verified` flag and a `verified_at` timestamp per user — no identity documents, numbers, or images are collected or stored. |
| FR-04 (revised) | New accounts SHALL start with `is_verified = False` and unlock automatically — with no admin step — the moment the user clicks their emailed verification link (or an admin manually flags them verified via Manage Users). |
| FR-07 (revised) | N/A — there is no admin review/rejection step under email verification. A user whose link expired or was lost MAY request it be re-sent, rate-limited to once every 5 minutes. |
| FR-08 (revised) | The system SHALL reject a registration email that fails AbstractAPI's deliverability/disposable-address check. This check soft-fails open (treats the email as valid) on any AbstractAPI timeout or error, so a third-party outage never blocks signup. |

FR-01, FR-05, and FR-06 required no change — they are still accurate exactly as originally written (FR-05 was lightly extended to also cover team creation/joining, which didn't exist as a gated action in v1.0).

### 3.2 Problem Management Lifecycle
| ID             | Requirement                      |
|----------------|----------------------------------|
| FR-09          | Verified posters SHALL be able to create a problem with:<br>title, category, detailed description, location/area,<br>business impact (optional), and file attachments. |
| FR-10          | The system SHALL display a public "Open Problems"<br>board showing only unassigned problems. |
| FR-11          | The system SHALL allow filtering of open problems by<br>category, date, and location. |
| FR-12          | Once a developer/team is approved by an admin, the<br>problem status SHALL change to "Assigned / Locked"<br>and become read-only to the public. |
| FR-13          | Locked problems SHALL remain fully visible (with chat<br>and progress) to the assigned developer, poster, and<br>admin only. |

**Implementation Update (3.2):** No changes to the requirements themselves — all five (FR-09 through FR-13) are implemented as originally specified. Two additions beyond the original spec: (1) filtering (FR-11) was upgraded from a plain form filter to a live/instant AJAX search box, combining title, poster, and location into one field; (2) admins gained a soft-delete capability (`is_deleted`) on problems, not present in v1.0, so a removed problem can be recovered rather than being destroyed outright.

### 3.3 Developer & Team Management

| ID             | Requirement                      |
|----------------|----------------------------------|
| FR-14          | Verified developers SHALL be able to click "Request to<br>Solve" on any open problem, submitting estimated<br>duration and a short proposal. |
| FR-15          | Developers SHALL be able to create a team (team name,<br>description) and invite other verified developers by<br>email/username. |
| FR-16          | Invited developers SHALL receive a notification and can<br>accept/decline. |
| FR-17          | A team leader SHALL apply to a problem on behalf of the<br>entire team. |
| FR-18          | Admin SHALL review individual or team applications and<br>either approve or reject. |
| FR-19          | Upon approval, the problem SHALL be locked to that<br>developer/team, and the start date recorded. |

**Implementation Update (3.3):**
* **FR-15** — implemented by **username only**, not email lookup, and with a stricter rule the original didn't specify: a team **cannot be created with zero invited members** — at least one valid developer username must be invited at creation time.
* **FR-16** — implemented with more than a bare notification: invited developers receive a **branded HTML email with Accept/Decline buttons** (signed token links, 7-day expiry) *in addition to* the in-app notification and dashboard "Pending Invitations" list.
* **FR-18** is still accurate exactly as written, but only for **problem applications**. It's important to distinguish this from **team formation**, which is a separate process with **no admin approval step at all** — see the new requirement below.
* FR-14, FR-17, and FR-19 required no change.

<ins>**FR-19a (new):** A team's status SHALL change from "forming" to "active" automatically the moment its first invited developer accepts — with no admin approval step. If a team has zero accepted invites and zero pending invites remaining (all expired or declined), its status SHALL change to "failed."</ins>

### 3.4 Project Cost Assessment & Escrow Down Payment (Paystack)
| ID             | Requirement                      |
|----------------|----------------------------------|
| ~~FR-20~~          | ~~After admin approval, the system SHALL present a<br>"Project Cost Assessment" form to both poster and<br>developer (separately or jointly).~~ |
| ~~FR-21~~          | ~~Both parties SHALL agree on a total project cost (in GHS)<br>via the platform.~~ |
| ~~FR-22~~          | ~~The system SHALL calculate 20% of the agreed total for<br>the poster and 20% for the developer.~~ |
| ~~FR-23~~          | ~~The system SHALL generate a Paystack payment<br>inline checkout for each party.~~ |
| ~~FR-24~~          | ~~The system SHALL only change problem status to "In<br>Progress / Deposits Confirmed" once both payments are<br>successfully received via Paystack webhook.~~ |
| FR-25          | The system SHALL generate a downloadable PDF Project<br>Agreement (using WeasyPrint) outlining total cost,<br>timeline, deliverables, and forfeiture terms. Both parties<br>MUST digitally agree (checkbox) before payment |
| ~~FR-26~~          | ~~If the developer quits or abandons: the developer's 20%<br>SHALL be transferred to the poster (admin initiates<br>Paystack Transfer).~~ |
| ~~FR-27~~          | ~~If the poster quits or cancels: the poster's 20% SHALL be<br>transferred to the developer.~~ |
| FR-28          | The platform MAY deduct a ~~2-5%~~<ins>configurable percentage (`ESCROW_PLATFORM_FEE_PERCENT`, default 3%)</ins> escrow management<br>fee from each down payment before holding or releasing<br>funds. |

**Implementation Update (3.4):** This is the largest single change in the whole project — the symmetric 20%/20% "both parties deposit, release once at the end" model was replaced with an asymmetric, milestone-driven model:
| ID (revised) | As Implemented |
|---|---|
| FR-20 (revised) | After admin approval, **an administrator** SHALL propose the agreed project cost and the poster's funding choice (70% or 100% upfront) — cost is admin-set, not jointly negotiated in-app between poster and developer. |
| FR-21 (revised) | Both the poster and the assigned developer/team leader SHALL each digitally tick consent ("agree") to the admin-proposed cost and terms before the poster may pay. |
| FR-22 (revised) | The system SHALL calculate the poster's due deposit as **70% or 100%** of the agreed cost (the poster's choice); **the developer/team pays nothing upfront.** |
| FR-23 (revised) | The system SHALL generate a Paystack inline checkout for the **poster only** — for the initial deposit, and again later for any top-up. |
| FR-24 (revised) | The escrow status SHALL move to "funded" once the poster's single deposit is verified via Paystack. The problem's status changes to "assigned" at the point of developer/team **approval** (FR-19), not at the point of funding. |
| FR-26 (revised) | If the developer/team quits or abandons, an admin SHALL manually transfer the escrow's **remaining undisbursed balance** to the poster — there is no fixed 20% developer deposit to forfeit, since the developer pays nothing upfront. |
| FR-27 (revised) | If the poster quits or cancels, an admin SHALL manually transfer the escrow's **remaining undisbursed balance** to the developer/team. |

FR-25 required no change — it is implemented exactly as specified, using WeasyPrint (with a documented fallback path for environments missing WeasyPrint's native GTK/Pango libraries).

<ins>**FR-28a (new):** If a milestone's release amount would exceed the currently funded balance (only possible when the poster chose 70% upfront), the system SHALL block that specific release, flag the milestone and the escrow "awaiting_topup," and notify the poster of the exact shortfall. Paying the top-up SHALL automatically retry every blocked milestone release, in milestone order.</ins>

### 3.5 ~~Progress Tracking (0% – 100%)~~ <ins>Milestone-Based Progress Tracking</ins>
| ID             | Requirement                      |
|----------------|----------------------------------|
| ~~FR-29~~          | ~~The assigned developer/team SHALL update progress<br>using a selector: 0% (Accepted), 30% (Initial Dev), 50%<br>(Mid-point), 80% (Near completion), 100% (Delivered).~~ |
| ~~FR-30~~          | ~~Each progress update SHALL require a short note and<br>may include an optional file upload.~~ |
| FR-31          | The poster SHALL receive an in-app and email<br>notification on every milestone update. |
| ~~FR-32~~          | ~~At 100%, the poster SHALL confirm delivery/sign-off.~~ |
| ~~FR-33~~          | ~~Upon sign-off, the system SHALL notify admin to release<br>escrowed funds back to both parties (or apply to final<br>settlement).~~ |

**Implementation Update (3.5):** The fixed five-step progress selector (0/30/50/80/100%) was replaced by admin-defined, arbitrarily-weighted **Milestones** — a much closer fit to real projects, where checkpoints rarely land on round numbers:
| ID (revised) | As Implemented |
|---|---|
| FR-29 (revised) | An administrator SHALL define one or more weighted Milestones per project (title + percentage weight); the weights across all of a project's milestones SHALL NOT exceed 100% in total. |
| FR-30 (revised) | The assigned developer/team lead SHALL submit each milestone with a required GitHub repository URL (validated `https://github.com/owner/repo` format — collected once on the project's first submission and reused for every later milestone), an optional note, and an optional file attachment. |
| FR-32 (revised) | The poster (or an admin) SHALL confirm each individual submitted milestone as it comes in — not just a single final 100% sign-off. Confirming the last milestone (or reaching 100% of `agreed_cost` released) automatically marks both the escrow and the problem "completed." |
| FR-33 (revised) | Confirming a milestone SHALL automatically (a) release that milestone's proportional share of the escrow to the developer via Paystack Transfer, net of the platform fee, with no separate manual admin release step, and (b) enqueue an asynchronous GitHub fork-sync of the project's repository into the platform's admin GitHub account. |

FR-31 required no change — the poster still gets both an in-app and email notification on every milestone submission, exactly as specified. **Extended in this revision:** every admin account now *also* receives an automatic notification (in-app + email) the moment a milestone is submitted, including the GitHub repository link and the developer's note, so there's a standing receipt confirming the submission was received without an admin having to go looking for it.

<ins>**FR-33a (new):** A scheduled management command SHALL scan funded escrows past a 7-day review window with no further milestone activity and automatically release the remaining balance, closing out stalled-but-otherwise-complete projects.</ins>

### 3.6 Per-Problem Real-Time Chat System
| ID             | Requirement                      |
|----------------|----------------------------------|
| FR-34          | Each assigned problem SHALL have a dedicated chat<br>room accessible only to poster, assigned developer(s),<br>and admin(s). |
| FR-35          | Chat SHALL support real-time messaging using Django<br>Channels + WebSockets. |
| FR-36          | Chat SHALL support file attachments (images, code<br>snippets, documents). |
| FR-37          | The system SHALL store full chat history in the database<br>for dispute resolution. |
| FR-38          | Admins SHALL be able to view and communicate in any chat room at any time. |

**Implementation Update (3.6):** No requirement changes — all five (FR-34 through FR-38) are implemented exactly as specified. One resilience addition beyond the original spec: FR-35's WebSocket broadcast (Redis-backed in production, in-memory in local dev without Redis) is now wrapped so that a broker outage never prevents a chat message from saving — the message still persists to the database (satisfying FR-37) even if the live push to other participants is temporarily skipped and logged instead of raising a server error.

### 3.7 Notification System
| ID             | Requirement                      |
|----------------|----------------------------------|
| FR-39          | The system SHALL send in-app notifications (bell icon)<br>for: Ghana Card verification, problem assignment,<br>payment confirmations, progress updates, new chat messages. |
| FR-40          | The system SHALL send email notifications for all the<br>above (using Django email backend). |

**Implementation Update (3.7):**
* **FR-39** — accurate except that "Ghana Card verification" no longer exists as an event (replaced by "email verification link sent / confirmed"); all other listed events (assignment, payment, progress/milestone updates, new chat messages) fire exactly as specified.
* **FR-40 (revised):** Email is delivered via **real SMTP** (Gmail, TLS on port 587) in production — not just "the Django email backend" in the abstract — as a **professionally structured, branded HTML email** (with a plain-text fallback) consisting of a subject line, a greeting, the message body, a sign-off, and a footer containing AfriSolve's contact email and notification-preference information. **Neither the email nor the underlying notification message contains decorative icons or emoji** — an explicit UX decision made in this revision (August 2026) after the original implementation had emoji prefixed onto notification text (e.g. "🎉 Team is now active!").

### 3.8 Admin Dashboard & Escrow Management
| ID             | Requirement                      |
|----------------|----------------------------------|
| FR-41          | Admin dashboard SHALL display queues for: ~~Ghana Card<br>verification,~~ problem approvals, developer applications. |
| FR-42          | Admin SHALL have an "Escrow Management" section<br>showing all active deposits, down payment amounts, and status. |
| FR-43          | Admin SHALL be able to manually trigger Paystack<br>Transfer API to release forfeited funds to the remaining party. |
| FR-44          | Admin SHALL be able to view any problem's chat logs<br>and progress history. |
| FR-45          | Admin SHALL have access to analytics: problems by<br>region, completion rate, active developers, total escrow volume. |

**Implementation Update (3.8):**
* **FR-41** — the Ghana Card verification queue no longer exists; it's replaced by an informational "Unverified Users" list (no action required from the admin — verification is fully self-service).
* **FR-42** — implemented as a dedicated, view-only **Manage Escrows** page with live search and status filtering; the actual escrow *actions* (propose, confirm, release) happen from each project's own chat/milestones screen, not from this list.
* **FR-43** and **FR-44** required no change — both implemented exactly as specified (FR-44's "progress history" now reads as Milestone history, since Milestones superseded the old fixed-step progress log described in 3.5, though the original free-form `ProgressUpdate` log also still exists as a separate feature).
* **FR-45 (confirmed implemented):** built as a live Chart.js dashboard with a 7-day/30-day/90-day/all-time date-range filter, three time-series charts (User Growth, Problems Posted vs. Resolved, Escrow Volume), and 8 summary stat cards (Total Users, Total Problems, Total Teams, Active Escrows, Completed Problems, Completion Rate, Active Developers, Unverified Users) — every card links straight through to its corresponding management page. ("Problems by region" is implemented as a region breakdown list rather than a chart.)

<ins>**FR-46 (new):** The admin dashboard/sidebar SHALL provide direct navigation links to every admin management page (Manage Users, Manage Problems, Manage Teams, Manage Escrows, GitHub Sync Status, Analytics) at all times, without requiring a return trip to the dashboard to click a card.</ins>

<ins>**FR-47 (new — GitHub Sync):** On milestone confirmation, the system SHALL enqueue a background task that forks the project's GitHub repository into the platform's admin GitHub account. Sync status (not_synced / pending / synced / failed) and any resulting fork URL SHALL be visible both on the milestone itself and on a dedicated admin "GitHub Sync Status" page, which also offers a manual per-milestone retry action for failed syncs.</ins>

## 4. External Interface Requirements
### 4.1 User Interfaces
* <b>Responsive Web:</b> A custom CSS design system (CSS variables, light/dark theming), Javascript, Django templates.
* <b>Public Board:</b> Card-based layout.
* <b>Dashboard (Poster/Developer):</b> List of assigned problems, progress bars, chat shortcut.
* <b>Admin Interface:</b> ~~Django admin customized plus custom views for escrow.~~ <ins>Fully custom server-rendered pages (not Django's built-in `/admin/`) for Users, Problems, Teams, Escrows, Notifications, GitHub Sync Status, and Analytics — each with soft-delete and live AJAX search/filtering, reachable through a persistent admin section in the sidebar.</ins>
* <ins>**(New)** Icon System:</ins> <ins>Lucide (self-hosted, no CDN dependency), replacing hand-rolled inline SVGs and emoji throughout the interface. Notification and email text is intentionally icon/emoji-free.</ins>
* <ins>**(New)** Live Search:</ins> <ins>Every major admin/public list (Users, Problems, Teams, Escrows, the public Problems board) uses a single debounced live-search box (AJAX, no page reload) instead of separate static filter fields, capped at 3 filter controls per page for consistency, all sharing one primary-blue "Filter" button color.</ins>

### 4.2 Payment Interface (Paystack)
* Inline Checkout: Pop-up modal for card/mobile money.
* Webhooks: charge.success to confirm down payments.
* Transfer API: For forfeiture payouts from platform account to user.
* All amounts in GHS.
* <ins>**(New)** Webhook signature verification: every incoming webhook's HMAC-SHA512 signature (computed over the raw request body) is compared, in constant time, against the `x-paystack-signature` header before the payload is trusted — satisfying NFR-06 below.</ins>
* <ins>**(New)** Deterministic mock mode: a Paystack reference prefixed `mock_`, or a secret key prefixed `sk_test_mock`, allows a full deposit-and-release cycle to be exercised with zero live network calls — used for automated tests and local development.</ins>

### 4.3 File Storage Interface
* Local filesystem for development.
* Cloudinary for production (~~Ghana Card images~~<ins>profile images, milestone attachments</ins>, problem attachments, chat files).

<ins>### 4.4 GitHub Interface (new in v2.0)
* REST API (`api.github.com`), `POST /repos/{owner}/{repo}/forks`, authenticated with a classic personal access token (`GITHUB_ADMIN_TOKEN`) scoped to the platform's admin GitHub account (`GITHUB_ADMIN_ACCOUNT`).
* Triggered asynchronously via Celery immediately after a milestone is confirmed.
* Failures (private/inaccessible repository, rate limiting, a 404) are caught and logged to the milestone's `github_sync_error` field, and never block milestone confirmation itself.</ins>

<ins>### 4.5 Email Interface (new in v2.0)
* SMTP (Gmail, port 587, TLS) in production; the console backend is used automatically only in local `DEBUG` mode when no SMTP host is configured.
* All transactional email — verification, team invites, and general notifications — is sent as branded HTML (with a plain-text fallback) via `EmailMultiAlternatives`, with a consistent subject/greeting/body/sign-off/footer structure and no icons or emoji.</ins>

## 5. Non-Functional Requirements
### 5.1 Performance
| ID             | Requirement                      |
|----------------|----------------------------------|
| NFR-01          | Page load time SHALL be < 5 seconds on 3G connections. |
| NFR-02          |	Chat messages SHALL be delivered in < 1 second via WebSockets. |
| NFR-03          | The system SHALL support 100 concurrent users at start. |

**Implementation Update (5.1):** No changes — these remain aspirational, un-load-tested targets, exactly as in v1.0. No performance benchmarking was performed as part of this revision.

### 5.2 Security & Data Privacy ~~(Ghana Card)~~ <ins>(Account & Payment Data)</ins>
| ID             | Requirement                      |
|----------------|----------------------------------|
| ~~NFR-04~~          | ~~Ghana Card numbers and images SHALL be encrypted.~~ |
| ~~NFR-05~~          |	~~Access to unencrypted Ghana Card data SHALL be<br>logged and restricted to superadmins only.~~ |
| NFR-06          | All Paystack webhooks SHALL verify signature headers. <ins>— **implemented**: HMAC-SHA512, constant-time comparison against `x-paystack-signature`.</ins> |
| NFR-07          | The system SHALL enforce HTTPS everywhere. <ins>— **implemented** in production (`SECURE_SSL_REDIRECT`, secure session/CSRF cookies, HSTS for 30 days including subdomains); intentionally left off under `DEBUG` so local HTTP development keeps working.</ins> |
| NFR-08          | User passwords SHALL be hashed using Django's PBKDF2. |

**Implementation Update (5.2):** NFR-04 and NFR-05 are moot and removed along with Ghana Card KYC — there is no unencrypted-or-encrypted identity data left to protect. NFR-06 and NFR-07 are both confirmed implemented (they were aspirational/unconfirmed in v1.0). NFR-08 required no change (Django's default).

<ins>**NFR-06a (new):** All configuration secrets SHALL be loaded from a `.env` file via `django-environ`; no hardcoded fallback values remain in source control for `SECRET_KEY` or `DB_PASSWORD`.</ins>

### 5.3 Reliability & Availability
| ID             | Requirement                      |
|----------------|----------------------------------|
| NFR-09          | 99% uptime during business hours (8 AM – 9 PM GMT). |
| NFR-10          |	Daily database backups (PostgreSQL) stored off-site. |
| NFR-11          | Paystack webhooks SHALL be idempotent (no duplicate payment processing). <ins>— **partially implemented**: `EscrowTransaction.paystack_reference` is a unique database constraint, so a duplicate webhook delivery for the same reference cannot create a second transaction row.</ins> |

**Implementation Update (5.3):** NFR-09 and NFR-10 remain unverified/aspirational — no uptime monitoring or backup automation was built or confirmed as part of this project. NFR-11 has a concrete, verifiable implementation detail added.

<ins>**NFR-11a (new):** A background-broker outage (Redis/Celery unreachable) SHALL NOT crash the request cycle. GitHub-sync enqueue failures and WebSocket chat-broadcast failures are both caught and logged, degrading gracefully instead of raising a server error — added specifically after this exact failure mode (an unhandled `redis.exceptions.ConnectionError` on chat message save) was observed during an end-to-end test run in August 2026.</ins>

### 5.4 Usability & Accessibility
| ID             | Requirement                      |
|----------------|----------------------------------|
| NFR-12          | Mobile-first responsive design. |
| NFR-13          |	All actions (pay, apply, update) give clear success/error feedback. |

**Implementation Update (5.4):** No changes to NFR-12/13. Two new usability requirements were added based on direct UX feedback during this revision:

<ins>**NFR-13a (new):** All "Filter" actions across the app SHALL use one consistent primary-blue button color, and list pages SHALL prefer a single live/instant search box over multiple static filter fields, capped at 3 total filter controls per page.</ins>

<ins>**NFR-13b (new):** Corner radii on buttons, cards, and panels SHALL stay restrained (4–10px) rather than heavily rounded, except for intentionally pill-shaped elements (the search box, avatars, status badges).</ins>

### 5.5 Legal & Compliance (Ghana)
| ID             | Requirement                      |
|----------------|----------------------------------|
| NFR-14          | Terms of Service and Escrow Policy SHALL be prominently<br>displayed before down payment. |

**Implementation Update (5.5):** No change, and not confirmed as implemented — this remains exactly as specified in v1.0. No dedicated Terms of Service / Escrow Policy display step was built or verified as part of this project; the downloadable PDF Project Agreement (FR-25) covers the cost/timeline/forfeiture terms of an individual project, but is not the same thing as a platform-wide ToS/Escrow Policy page.

## 6. Other Requirements
### 6.1 Training Requirements 
* Admin training manual (escrow management, dispute resolution).
* Video tutorials for posters/developers (Ghana Card upload, down payment flow).

### 6.2 Future API 
* Public REST API for external problem sources (e.g., NGOs submitting problems).

**Implementation Update (6):** No changes — Section 6 remains entirely aspirational/future work, exactly as in v1.0. (Note: 6.1's "Ghana Card upload" tutorial topic is now moot per section 3.1's changes, but the training-materials requirement itself was never built either way, so it's left as written rather than edited.)

# 7. Context Diagram 
This is a low level diagram showing the major features in the software project AfriSolve Hub. <br>
![Context Diagram](static/images/afrisolve_context_diagram.svg)

**Implementation Update (7):** The context diagram was not regenerated for this revision — it still reflects the v1.0 architecture (Ghana Card verification, 20/20 escrow). Treat it as historical/superseded by the rest of this document until it is redrawn.

<br><br>

## <ins>8. Implementation Summary (new in v2.0)</ins>

<ins>This section consolidates every capability that was actually built beyond what the original v1.0 SRS specified — either entirely new features, or scope changes big enough to deserve a one-line summary in one place. Full detail for each lives in its "Implementation Update" note above.</ins>

| Area | What Changed |
|---|---|
| **Identity verification** | Ghana Card KYC removed entirely → self-service email link verification (24h expiry, AbstractAPI deliverability check at signup). |
| **Escrow model** | Symmetric 20%/20% deposit → poster-only 70%/100% upfront deposit, released automatically and proportionally per confirmed milestone, with a top-up gate when the 70% deposit is exhausted. |
| **Progress tracking** | Fixed 0/30/50/80/100% selector → admin-defined, percentage-weighted Milestones tied directly to escrow release. |
| **GitHub integration** | Entirely new: milestone confirmation triggers an async fork of the developer's repo into the platform's GitHub account, with sync-status tracking and admin retry. |
| **Team formation** | Invite-only, requires ≥1 invitee at creation, activates automatically on first accepted invite — no admin approval step (distinct from problem-application approval, which is unchanged). |
| **Admin tooling** | Django's built-in `/admin/` replaced by fully custom Manage Users/Problems/Teams/Escrows/Notifications pages (soft-delete, live search), a GitHub Sync Status page, and a persistent sidebar navigation section. |
| **Analytics dashboard** | Entirely new: live Chart.js dashboard (User Growth, Problems Posted vs. Resolved, Escrow Volume), date-range filter, 8 clickable summary stat cards. |
| **Icon system** | Hand-rolled SVGs/emoji → self-hosted Lucide icon library; notifications and emails are explicitly icon/emoji-free. |
| **Email format** | Bare plain-text `send_mail()` → branded HTML emails (subject/greeting/body/sign-off/footer with contact email) via real Gmail SMTP, with a plain-text fallback. |
| **Live search/filtering** | Static filter forms → one debounced live-search box per list page (max 3 filter controls), consistent primary-blue filter buttons across the app. |
| **Security hardening** | Paystack webhook HMAC-SHA512 signature verification and production HTTPS/HSTS enforcement, both confirmed implemented; `django-environ`-based secrets with no hardcoded fallbacks. |
| **Background processing** | Entirely new: Celery worker + beat (Redis-backed) for the GitHub sync task and the weekly team-invitation-expiry sweep, with graceful degradation if the broker is unreachable. |
