---
name: migrate-jakarta-to-quarkus
description: Migrate Jakarta EE/OpenLiberty apps to Quarkus. One-shot autonomous execution.
---

# Jakarta to Quarkus Migration

Execute autonomously. Do not ask questions unless blocked.

## Constraints

- Work inside project root only. Preserve business behavior.
- Prioritize compilation over style. Compilation > deploy > tests.
- Log key events in `migration-artifacts/migration.log` (see `references/MONOLOUGE.md`).

## Token Efficiency

- **Batch writes**: group 5-10 file edits per tool call.
- **Read only what you edit**: no bulk reads.
- **Truncate output**: pipe build/deploy logs through `tail -50` or `grep`.
- **No re-reads**: after writing a file, trust the write confirmed.

## Workflow

### 1. Inspect

Identify: build files, module layout, JAX-RS resources, CDI beans, JPA entities, server.xml. Detect JSF: `find . -name "*.xhtml" | head -5`.

### 2. Migrate Dependencies

Replace Jakarta/OpenLiberty deps with Quarkus BOM/extensions. Remove OpenLiberty plugin. Add Quarkus build plugin.

**Critical rules:**
- Quarkus needs *extensions* (not plain Maven deps) for framework features. See `references/quarkus-extension-mapping.md`.
- Never add explicit `com.fasterxml.jackson` deps — `quarkus-resteasy-jackson` provides Jackson.
- Add JDBC driver extension (`quarkus-jdbc-derby`, `quarkus-jdbc-postgresql`) if using JPA.
- If `.xhtml` files exist, MUST add `quarkus-faces` extension. See `references/jsf-to-quarkus-mapping.md`.
- **Do NOT invent dependency versions** — use BOM-managed versions or search Maven Central.

Read: `references/dependency-mapping.md`, `references/quarkus-extension-mapping.md`, `references/database-migration.md`, `references/ejb-to-cdi-mapping.md`

### 3. Migrate Configuration

Convert OpenLiberty/MicroProfile keys to Quarkus properties. Preserve ports, datasource settings. Keep config in `src/main/resources/application.properties`.

Read: `references/config-mapping.md`, `references/database-migration.md`

### 4. Refactor Code

Replace OpenLiberty-specific patterns with Quarkus conventions. Normalize injection/transactions to Quarkus-compatible Jakarta usage. Migrate `javax` → `jakarta` namespace if needed.

Read: `references/code-mapping.md`, `references/jsf-to-quarkus-mapping.md`, `references/javax-to-jakarta-namespace.md`, `references/smallrye-messaging.md`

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
1. Base: `maven:3.9-ibm-semeru-21`
2. Copy Maven mirror settings: `COPY --from=base /root/.m2/settings.xml /root/.m2/settings.xml` (or write the mirror into the Dockerfile)
3. Install runtime deps (e.g., message broker for JMS)
4. Copy project, build: `mvn clean package -DskipTests`
5. Start: `java -jar target/quarkus-app/quarkus-run.jar`

```bash
docker build -t migrated-app . && docker run -d --name test-app -p 8080:8080 migrated-app
sleep 10 && docker logs test-app 2>&1 | tail -50
```

#### Fix runtime errors
For each error in logs (look for `Caused by:`):
1. Identify root cause
2. Apply minimal fix
3. `docker rm -f test-app; docker build -t migrated-app . && docker run -d --name test-app -p 8080:8080 migrated-app`
4. Check logs again. Repeat until `Listening on:` appears or no safe fix remains.

**Common errors:**
- `ClassNotFoundException: javax.*` → migrate `javax` to `jakarta` imports
- Missing features in `Installed features:` → add Quarkus extension (not plain dep)
- `ClassNotFoundException: com.fasterxml.jackson.*` → remove explicit Jackson deps
- `Table not found` → set `quarkus.hibernate-orm.database.generation=drop-and-create`

#### Verify endpoints
```bash
docker exec test-app curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/
```
- If `.xhtml` pages return 404: add `quarkus-faces` extension
- If REST returns 404: add `quarkus-rest`/`quarkus-resteasy-jackson` extension
- If DB connection errors: must use in-memory DB (Derby/H2), NOT PostgreSQL (no DB server in deploy env)

**Do not declare complete until the app starts AND serves its pages/endpoints.**

## Execution Policy

- If compile fails after 3 fix attempts, move to deploy anyway with best-effort fixes.
- If deploy fails after 3 iterations, document blockers.
- Never claim success without deploy + endpoint verification.
