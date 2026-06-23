# Spring Boot → Jakarta EE Dependency Changes

## Remove ALL Spring Dependencies
```xml
<!-- REMOVE these -->
<dependency>org.springframework.boot:spring-boot-starter-*</dependency>
<dependency>org.springframework:spring-*</dependency>
<dependency>org.springframework.boot:spring-boot-maven-plugin</dependency>
```

## Add Jakarta EE API
```xml
<!-- Option A: Full Jakarta EE API -->
<dependency>
    <groupId>jakarta.platform</groupId>
    <artifactId>jakarta.jakartaee-api</artifactId>
    <version>10.0.0</version>
    <scope>provided</scope>
</dependency>

<!-- Option B: Individual APIs -->
<dependency>
    <groupId>jakarta.servlet</groupId>
    <artifactId>jakarta.servlet-api</artifactId>
    <version>6.0.0</version>
    <scope>provided</scope>
</dependency>
<dependency>
    <groupId>jakarta.ws.rs</groupId>
    <artifactId>jakarta.ws.rs-api</artifactId>
    <version>3.1.0</version>
    <scope>provided</scope>
</dependency>
<!-- etc. -->
```

## Add MicroProfile Config (for @ConfigProperty)
```xml
<dependency>
    <groupId>org.eclipse.microprofile.config</groupId>
    <artifactId>microprofile-config-api</artifactId>
    <version>3.1</version>
    <scope>provided</scope>
</dependency>
```

## Database Drivers
Open Liberty bundles Derby. For PostgreSQL:
```xml
<dependency>
    <groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId>
    <version>42.7.3</version>
    <scope>provided</scope>
</dependency>
```
Place the JAR in `src/main/liberty/shared/resources/` and reference in server.xml.

## Add Liberty Maven Plugin
```xml
<plugin>
    <groupId>io.openliberty.tools</groupId>
    <artifactId>liberty-maven-plugin</artifactId>
    <version>3.10.3</version>
</plugin>
```

## Remove Spring Boot Maven Plugin
```xml
<!-- REMOVE -->
<plugin>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-maven-plugin</artifactId>
</plugin>
```
