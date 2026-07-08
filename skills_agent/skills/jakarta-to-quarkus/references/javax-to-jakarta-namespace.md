# javax → jakarta Namespace Migration

## Critical for Quarkus 3+
Quarkus 3+ uses the `jakarta.*` namespace exclusively. All `javax.*` imports
MUST be migrated to `jakarta.*`.

## Common Migrations
| javax (OLD) | jakarta (NEW) |
|---|---|
| `javax.servlet.*` | `jakarta.servlet.*` |
| `javax.persistence.*` | `jakarta.persistence.*` |
| `javax.inject.*` | `jakarta.inject.*` |
| `javax.validation.*` | `jakarta.validation.*` |
| `javax.annotation.*` | `jakarta.annotation.*` |
| `javax.enterprise.*` | `jakarta.enterprise.*` |
| `javax.transaction.*` | `jakarta.transaction.*` |
| `javax.ws.rs.*` | `jakarta.ws.rs.*` |
| `javax.mail.*` | `jakarta.mail.*` |
| `javax.xml.ws.*` | `jakarta.xml.ws.*` |
| `javax.ejb.*` | Remove (not available in Quarkus; use CDI) |
| `javax.faces.*` | `jakarta.faces.*` |

## Maven Dependencies
Also update Maven dependency coordinates:
- `javax.servlet:javax.servlet-api` → `jakarta.servlet:jakarta.servlet-api` (or use `quarkus-undertow`)
- `javax.persistence:javax.persistence-api` → `jakarta.persistence:jakarta.persistence-api` (or use `quarkus-hibernate-orm`)
- `javax.validation:validation-api` → `jakarta.validation:jakarta.validation-api` (or use `quarkus-hibernate-validator`)

## Automated Fix
Use OpenRewrite or a find-and-replace:
```bash
find . -name "*.java" -exec sed -i 's/javax\.servlet/jakarta.servlet/g' {} +
find . -name "*.java" -exec sed -i 's/javax\.persistence/jakarta.persistence/g' {} +
# etc.
```
