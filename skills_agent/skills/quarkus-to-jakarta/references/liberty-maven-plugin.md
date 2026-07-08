# Liberty Maven Plugin Configuration

## Required Plugin

Every Jakarta EE project deployed to Open Liberty MUST include the Liberty Maven Plugin
in pom.xml:

```xml
<plugin>
    <groupId>io.openliberty.tools</groupId>
    <artifactId>liberty-maven-plugin</artifactId>
    <version>3.10.3</version>
    <configuration>
        <serverName>defaultServer</serverName>
        <appsDirectory>apps</appsDirectory>
    </configuration>
</plugin>
```

## Version

- Use version `3.10.3` (current stable as of 2025)
- Do NOT use `3.11` — it does not exist in Maven Central
- Do NOT use `3.11.1` or higher unless you verify it exists

## Dockerfile CMD

The test Dockerfile uses `CMD ["mvn", "liberty:run"]`. This requires:
1. The `liberty-maven-plugin` in pom.xml (as above)
2. A `server.xml` in `src/main/liberty/config/server.xml`
3. The `localConnector-1.0` feature in server.xml

## WAR Packaging

Open Liberty apps MUST use WAR packaging:

```xml
<packaging>war</packaging>
```

Do NOT change to JAR packaging. The Liberty Maven Plugin deploys WAR files.

## Required Directories

```
src/
  main/
    liberty/
      config/
        server.xml        # Open Liberty server configuration
    java/                 # Java source code
    webapp/               # Web resources (JSP, XHTML, HTML)
      WEB-INF/
        beans.xml         # Required for CDI
  test/
    java/                 # Test source code
```
