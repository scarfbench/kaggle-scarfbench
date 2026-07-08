---
name: migrate-jakarta-to-spring
description: Migrate Jakarta EE/OpenLiberty apps to Spring Boot. One-shot autonomous execution.
---

# Jakarta to Spring Migration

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

Replace Jakarta/OpenLiberty deps with Spring Boot starters. Remove OpenLiberty plugin.

**Critical rules:**
- Spring Boot Maven Plugin with `repackage` goal is REQUIRED. Without it, `mvn package` produces a non-executable jar. See `references/spring-boot-maven-plugin.md`.
- If `.xhtml` files exist, MUST add JoinFaces or rewrite to Thymeleaf. See `references/jsf-to-spring-mapping.md`.
- Add `spring-boot-starter-validation` if source has `@NotNull`/`@Size`. Add `spring-boot-starter-data-jpa` if `@Entity`. Add `spring-boot-starter-websocket` if `@ServerEndpoint`.
- Add JDBC driver dep (`org.apache.derby:derby` for Derby, `org.postgresql:postgresql` for PostgreSQL). OpenLiberty bundles these; Spring Boot does not.
- **Do NOT invent dependency versions** — use BOM-managed versions or search Maven Central.

Read: `references/dependency-mapping.md`, `references/spring-boot-maven-plugin.md`, `references/cdi-to-spring-mapping.md`

### 3. Migrate Configuration

Convert OpenLiberty/MicroProfile keys to Spring properties. Preserve ports, datasource settings. Keep config in `src/main/resources/application.properties` or `application.yml`.

Read: `references/config-mapping.md`, `references/database-and-messaging.md`

### 4. Refactor Code

Replace CDI/JAX-RS annotations with Spring equivalents. Replace JAX-RS resources with Spring MVC controllers. Add Spring Boot entrypoint.

**Preserve exact error messages.** When the Jakarta app returns "Missing required parameter: name", the Spring controller MUST return the identical string. Smoke tests assert exact text.

Read: `references/code-mapping.md`, `references/jsf-to-spring-mapping.md`, `references/cdi-to-spring-mapping.md`, `references/jaxrs-to-spring-rest.md`, `references/database-and-messaging.md`, `references/websocket-to-spring.md`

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
3. Install runtime deps (e.g., ActiveMQ for JMS)
4. Copy project, build: `mvn clean package -DskipTests`
5. Start: `java -jar target/<artifact>.jar`

```bash
docker build -t migrated-app . && docker run -d --name test-app -p 8080:8080 migrated-app
sleep 10 && docker logs test-app 2>&1 | tail -50
```

#### Fix runtime errors
For each error in logs (look for `Caused by:`):
1. Identify root cause
2. Apply minimal fix
3. `docker rm -f test-app; docker build -t migrated-app . && docker run -d --name test-app -p 8080:8080 migrated-app`
4. Check logs again. Repeat until `Started <App>` appears or no safe fix remains.

**Common errors:**
- `no main manifest attribute` → add `spring-boot-maven-plugin` with `repackage` goal
- `ClassNotFoundException` for app classes → thin jar; ensure repackage goal runs
- `DataSource`/`JDBC driver` not found → add driver dep (e.g., `org.apache.derby:derby`)
- JSF pages not rendering → add JoinFaces or rewrite to Thymeleaf

#### Verify endpoints
```bash
docker exec test-app curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/
```
- If `.xhtml` pages return 404: add JoinFaces
- If REST returns 404: check `@RestController`/`@RequestMapping` and context path
- If DB connection errors: must use in-memory DB (Derby/H2), NOT PostgreSQL (no DB server in deploy env)
- If `Whitelabel Error Page`: check `server.servlet.context-path` matches app URL structure

**Do not declare complete until the app starts AND serves its pages/endpoints.**

## Execution Policy

- If compile fails after 3 fix attempts, move to deploy anyway with best-effort fixes.
- If deploy fails after 3 iterations, document blockers.
- Never claim success without deploy + endpoint verification.
