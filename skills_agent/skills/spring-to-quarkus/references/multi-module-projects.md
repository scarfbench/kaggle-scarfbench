# Multi-Module Maven Projects

## Root POM
- Every multi-module project MUST have a root `pom.xml` with `<packaging>pom</packaging>` and `<modules>` listing all submodules
- The root pom.xml must be in the project root directory (same as the Dockerfile WORKDIR)
- If the original project used a parent POM, create an aggregating root POM that references the submodules

## Quarkus Build Plugin
- The module containing the Quarkus application MUST have the `quarkus-maven-plugin` configured:
  ```xml
  <plugin>
    <groupId>io.quarkus</groupId>
    <artifactId>quarkus-maven-plugin</artifactId>
    <executions><execution><goals><goal>build</goal></goals></execution></executions>
  </plugin>
  ```
- Without this, `mvn package` produces a plain JAR, not the `target/quarkus-app/quarkus-run.jar` that the Dockerfile CMD expects

## Dockerfile Paths
- In multi-module projects, the Quarkus runner JAR is in the submodule's `target/` directory (e.g., `async-service/target/quarkus-app/quarkus-run.jar`)
- The Dockerfile CMD must use the correct path relative to the WORKDIR
- If WORKDIR is `/app`, the CMD must reference the submodule path
