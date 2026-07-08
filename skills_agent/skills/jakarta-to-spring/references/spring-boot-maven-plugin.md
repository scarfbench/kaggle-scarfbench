# Spring Boot Maven Plugin (Required)

When converting from Jakarta EE to Spring Boot, you MUST change the packaging
from WAR to JAR and add the Spring Boot Maven Plugin. Without it, `mvn package`
produces a non-executable artifact that cannot start.

## Change Packaging
In pom.xml, change:
```xml
<packaging>war</packaging>
```
to:
```xml
<packaging>jar</packaging>
```
Or simply remove the `<packaging>` element entirely — JAR is the default.

## Remove
- `war` packaging declaration
- Any `maven-war-plugin` configuration
- Open Liberty / `liberty-maven-plugin` (the entire server is replaced by Spring Boot's embedded Tomcat)

## Add to pom.xml
```xml
<build>
  <plugins>
    <plugin>
      <groupId>org.springframework.boot</groupId>
      <artifactId>spring-boot-maven-plugin</artifactId>
      <executions>
        <execution>
          <goals>
            <goal>repackage</goal>
          </goals>
        </execution>
      </executions>
    </plugin>
  </plugins>
</build>
```

## Parent POM
If using `spring-boot-starter-parent`, the plugin is inherited. Otherwise, you must
add it explicitly AND set the version.

## Multi-Module Projects
In multi-module projects, the Spring Boot plugin goes in the module that contains
the application class (the one with `@SpringBootApplication`), NOT in the parent POM.
The Dockerfile will find the JAR automatically.

## Delete Liberty Configuration
Remove the entire `src/main/liberty/` directory — Spring Boot doesn't use it.
Remove `server.xml`, `ibm-web-bnd.xml`, and any Liberty-specific config files.

## Verification
After `mvn package`, the target/ directory should contain:
  - `<artifactId>-<version>.jar` (the fat jar, typically 30-80MB)
  - `<artifactId>-<version>.jar.original` (the thin jar)

Run `java -jar target/*.jar` locally to verify it starts before committing.
