# Candidate profile — sent to DeepSeek on every match score

Edit this file. It is appended to the analyze prompt so scoring reflects YOUR real profile, not just the LaTeX resume.

**Structured keywords, crawl filters, and score-cap numbers** live in [`match_criteria.json`](match_criteria.json) in this same folder (see `GET /api/match-config` when the app is running). Index: [`README.md`](README.md).

## Strong — count as matches

- Languages: **Python**, **TypeScript**, **Go**
- Backend / platform / distributed systems / APIs / payments / DeFi / crypto infrastructure
- **AWS** cloud infrastructure: ECS, Lambda, RDS, S3, IAM, autoscaling, VPC, CloudWatch
- CI/CD: CodePipeline, GitHub Actions, AWS CDK, Jenkins
- Databases: PostgreSQL, Redis, DynamoDB, Kafka, MongoDB
- Can **lead small teams** (3–8 engineers), staff-level backend scope
- Can read Solidity / smart contracts — **do not** count as a Solidity developer

## Weak / not my stack — penalize score if JD requires these

- **Java**, **Spring**, **Rust**, **C++** — not primary languages; gap not partial
- **React**, **Angular**, **Vue**, frontend UI work — **not a frontend developer**
- **QA / SDET / test automation** roles — not a tester; score should be very low
- Mobile: iOS, Android, Swift, Kotlin for app dev
- Writing **Solidity** / smart contract development

## Role preferences (for scoring)

- Target: **Senior / Staff / Principal / Lead** backend or platform engineer
- Experience band: **6+ years**, prefer under 12 years stated in JD
- Domains I want: DeFi, crypto, fintech, payments, high-scale backend, cloud-heavy, fintech, web3
- Skip / score low: pure frontend, QA automation, mobile-only, Solidity dev roles, pure DevOps/InfraOps/SRE operations without backend feature/API/service design

## Scoring instructions for the model

- **Required language missing** (Kotlin, Java, Node.js, Rust, C++, Swift, etc. when JD requires them) → **match_score ≤ 40** for one; **≤ 28** for two or more. Never label "Strong" if a required language is a gap.
- **Technology stack mismatch** (mobile, embedded, IoT, Terraform required but absent, etc.) → subtract heavily; multiple tool gaps → **≤ 45**
- **Location mismatch** (different city/country than JD, relocation not realistic) → **≤ 50**; combined with language gaps → **≤ 28**
- Missing Java/Rust/C++ when JD requires them → gap not partial; score cap as above
- JD is frontend-heavy → match_score under 30, can_apply maybe/no
- JD is QA/test automation → match_score under 20
- JD is pure DevOps/InfraOps/SRE operations (Linux admin, Kubernetes ops, on-call, WAF/network policy, Bash) with no backend feature/API/service design → match_score under 45
- Job title matters: DevOps Engineer, InfraOps, SRE, Cloud Infrastructure, Accelerator Program, Graduate, Junior, or Intern titles are not target Staff/Senior backend roles; cap under 35 unless backend feature/API/service design is explicit
- **70+ only** when required languages/tools are **have** or defensible **partial** — backend overlap alone is not enough
- Python/Go/TS + AWS + backend scope → boost only when must-haves are met
- Partial overlap only when resume truly supports it (e.g. Flask vs FastAPI)
