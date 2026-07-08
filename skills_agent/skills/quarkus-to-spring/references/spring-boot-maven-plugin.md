## Spring Boot Maven Plugin (Required)

When converting from Quarkus to Spring Boot, you MUST replace the Quarkus build plugin
with the Spring Boot Maven Plugin. Without it, `mvn package` produces a thin jar
that cannot start (`Error: Unable to access jarfile target/*.jar`).

### Remove
- `io.quarkus:quarkus-maven-plugin` (all executions)

### Add to pom.xml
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

### Parent POM
If using `spring-boot-starter-parent`, the plugin is inherited. Otherwise, you must
add it explicitly AND set the version.

### Multi-Module Projects
In multi-module projects, the Spring Boot plugin goes in the module that contains
the application class (the one with `@SpringBootApplication`), NOT in the parent POM.
The Dockerfile CMD must reference the correct submodule's target directory:
  - WRONG: `target/*.jar`
  - RIGHT: `roster-boot/target/*.jar`

### Verification
After `mvn package`, the target/ directory should contain:
  - `<artifactId>-<version>.jar` (the fat jar, typically 30-80MB)
  - `<artifactId>-<version>.jar.original` (the thin jar)

Run `java -jar target/*.jar` locally to verify it starts before committing.
