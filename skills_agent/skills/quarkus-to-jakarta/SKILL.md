---
name: migrate-quarkus-to-jakarta
description: Migrate Quarkus apps to Jakarta EE/OpenLiberty. One-shot autonomous execution.
---

# Quarkus to Jakarta Migration (OpenLiberty)

Execute autonomously. Do not ask questions unless blocked.

## Constraints

- Work inside project root only. Preserve business behavior.
- Prioritize compilation over style. Compilation > deploy > tests.
- Target OpenLiberty runtime for Jakarta EE packaging, APIs, and configuration.
- Log key events in `migration-artifacts/migration.log` (see `references/MONOLOUGE.md`).

## Token Efficiency

- **Batch writes**: group 5-10 file edits per tool call.
- **Read only what you edit**: no bulk reads.
- **Truncate output**: pipe build/deploy logs through `tail -50` or `grep`.
- **No re-reads**: after writing a file, trust the write confirmed.

## Workflow

### 1. Inspect

Identify: build files, module layout, JAX-RS resources, CDI beans, Quarkus extensions, application.properties. Detect JSF: `find . -name "*.xhtml" | head -5`.

### 2. Migrate Dependencies

Replace Quarkus BOM/extensions with Jakarta APIs and OpenLiberty deps. Remove Quarkus plugin. Add WAR packaging and OpenLiberty plugin.

**Critical rules:**
- OpenLiberty features in `server.xml` MUST use exact Liberty feature identifiers, NOT Jakarta EE spec names. Use `restfulWS-3.1` (not `jaxrs-3.1`), `persistence-3.1` (not `jpa-3.1`), `faces-4.0` (not `jsf-4.0`). See `references/open-liberty-feature-names.md`.
- If `.xhtml` files exist, MUST include `faces-4.0` feature in `server.xml`.
- Ensure `liberty-maven-plugin` is in pom.xml or Dockerfile `mvn liberty:run` will fail.
- **Do NOT invent dependency versions** — use BOM-managed versions or search Maven Central.

Read: `references/dependency-mapping.md`, `references/open-liberty-feature-names.md`, `references/liberty-maven-plugin.md`

### 3. Migrate Configuration

Convert Quarkus keys to OpenLiberty/Jakarta equivalents. Move runtime concerns into `server.xml`/variables. Preserve datasource settings.

Read: `references/config-mapping.md`

### 4. Refactor Code

Keep/normalize Jakarta APIs. Remove Quarkus-specific abstractions. Replace Panache with JPA/EntityManager. Ensure OpenLiberty-compatible packaging.

Read: `references/code-mapping.md`, `references/quarkus-to-jakarta-migration.md`, `references/open-liberty-feature-names.md`

### 5. Compile → Deploy → Verify (Iterative)

**This is the most important step.** A migration that compiles but doesn't start is incomplete.

#### Compile
```bash
mvn -q -Dmaven.repo.local=.m2repo clean package
```
If you get HTTP 429 errors from Maven Central, use the pre-configured mirror: `mvn -s /root/.m2/settings.xml ...`
If compile fails, fix and retry (max 3 attempts). If still failing, continue with what works.

#### Deploy
Create a `Dockerfile`:
1. Base: `icr.io/appcafe/open-liberty:full-java21`
2. Copy `src/main/liberty/config/server.xml` to `/config/`
3. Copy WAR to `/config/apps/`
4. Run: `mvn liberty:run` or configure server to start app

```bash
docker build -t migrated-app . && docker run -d --name test-app -p 9080:9080 migrated-app
sleep 10 && docker logs test-app 2>&1 | tail -50
```

#### Fix runtime errors
For each error in logs (look for `Caused by:`):
1. Identify root cause
2. Apply minimal fix
3. `docker rm -f test-app; docker build -t migrated-app . && docker run -d --name test-app -p 9080:9080 migrated-app`
4. Check logs again. Repeat until `CWWKF0011I` appears or no safe fix remains.

**Common errors:**
- `CWWKF0001E: Feature ... not found` → wrong feature name; use exact identifier from `references/open-liberty-feature-names.md`
- EE 11 features (`faces-4.1`, `cdi-4.1`, `persistence-3.2`) do NOT exist in OpenLiberty 26.0.0.4 — use EE 10 equivalents
- `CWWKM2187E: The application ... did not start` → read full error above, look for `Caused by:`
- `beans.xml not found` → ensure `src/main/webapp/WEB-INF/beans.xml` exists

#### Verify endpoints
```bash
docker exec test-app curl -s -o /dev/null -w "%{http_code}" http://localhost:9080/<context-root>/
```
- If `.xhtml` pages return 404: add `faces-4.0` feature to `server.xml`
- If REST returns 404: add `restfulWS-3.1` feature, check `@ApplicationPath`
- If DB connection errors: must use in-memory DB (Derby/H2), NOT PostgreSQL (no DB server in deploy env)

**Do not declare complete until the app starts AND serves its pages/endpoints.**

## Execution Policy

- If compile fails after 3 fix attempts, move to deploy anyway with best-effort fixes.
- If deploy fails after 3 iterations, document blockers.
- Never claim success without deploy + endpoint verification.
