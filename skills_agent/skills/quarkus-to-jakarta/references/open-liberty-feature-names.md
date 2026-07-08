# Open Liberty Feature Names (server.xml)

## Critical Rule

Open Liberty features in server.xml MUST use the exact Liberty feature identifier,
NOT the Jakarta EE specification name. Features are case-sensitive and require version
suffixes. Using wrong names causes CWWKF1299E errors and the server won't start.

## Jakarta EE 10 Features (Open Liberty 26.0.0.4)

| Jakarta EE Spec Name | Open Liberty Feature | Notes |
|---|---|---|
| JAX-RS 3.1 | `restfulWS-3.1` | NOT `jaxrs-3.1`. Case-sensitive! |
| JPA 3.1 | `persistence-3.1` | NOT `jpa-3.1` |
| JSF 4.0 | `faces-4.0` | NOT `jsf-4.0` |
| JSP 3.1 | `pages-3.1` | NOT `jsp-3.1` |
| JMS 3.1 | `messaging-3.1` | NOT `jms-3.1` |
| EL 5.0 | `expressionLanguage-5.0` | NOT `el-5.0` |
| JAXB 4.0 | `xmlBinding-4.0` | NOT `jaxb-4.0` |
| JAX-WS 4.0 | `xmlWS-4.0` | NOT `jaxws-2.1` or `jaxws-4.0` |
| JTA 2.0 | `transaction-2.0` | NOT `jta-2.0` |
| Bean Validation 3.0 | `beanValidation-3.0` | Case-sensitive: capital V |
| CDI 4.0 | `cdi-4.0` | Same name as spec |
| Servlet 6.0 | `servlet-6.0` | Same name as spec |
| JSON Binding 3.0 | `jsonb-3.0` | Same name as spec |
| JSON Processing 2.1 | `jsonp-2.1` | Same name as spec |
| WebSocket 2.1 | `websocket-2.1` | Same name as spec |
| EJB Lite 4.0 | `enterpriseBeansLite-4.0` | NOT `ejblite-4.0` |
| EJB 4.0 | `enterpriseBeans-4.0` | NOT `ejb-4.0` |
| JSTL 3.0 | `pages-3.1` | JSTL is included in `pages` feature |
| Interceptors 2.2 | `interceptor-2.2` | NOT `interceptors-2.2` |
| Security | `appSecurity-5.0` | |
| Concurrency 3.0 | `concurrent-3.0` | |

## Additional Open Liberty Features (not Jakarta EE spec)

| Feature | Identifier | Purpose |
|---|---|---|
| Local Connector | `localConnector-1.0` | Required for `mvn liberty:run` |
| Distributed Map | `distributedMap-1.0` | Caching |

## Critical Rules

1. **Always use versioned feature names.** Never use versionless names like
   `<feature>restfulWS</feature>` — this causes CWWKF1516E errors.
2. **Do NOT use Jakarta EE 11 features.** Open Liberty 26.0.0.4 targets EE 10.
   Features like `faces-4.1`, `cdi-4.1`, `servlet-6.1`, `persistence-3.2`
   do not exist and will cause CWWKF1299E.
3. **Always include `localConnector-1.0`** for `mvn liberty:run` to work.
4. **There is NO `jdbc-*` feature in Open Liberty.** JDBC support comes from
   `persistence-3.1` (for JPA) or is built-in for datasource configuration.
   Do NOT add `<feature>jdbc-4.2</feature>` or `<feature>jdbc-4.3</feature>`
   to server.xml — these do not exist and will cause CWWKF1299E.
   Instead, define a `<dataSource>` element in server.xml:
   ```xml
   <dataSource id="DefaultDataSource" jndiName="jdbc/default">
       <jdbcDriver libraryRef="DerbyLib"/>
       <properties.derby.embedded databaseName="memory:testdb" createDatabase="create"/>
   </dataSource>
   <library id="DerbyLib">
       <file name="${shared.resource.dir}/derby.jar"/>
   </library>
   ```

## Provisioning Derby JDBC Driver for Open Liberty

Open Liberty does NOT bundle the Derby JDBC driver. If your `server.xml` references
DerbyLib for a datasource, you MUST provide the driver JAR:

### Method 1: Maven dependency (recommended)
Add the Derby dependency to pom.xml — the liberty-maven-plugin will copy it:
```xml
<dependency>
    <groupId>org.apache.derby</groupId>
    <artifactId>derby</artifactId>
    <version>10.15.2.0</version>
    <scope>runtime</scope>
</dependency>
```

### Method 2: Shared resources directory
Place `derby.jar` in `src/main/liberty/shared/resources/derby.jar`.
The liberty-maven-plugin copies this to `${shared.resource.dir}/` at deploy time.

## Example server.xml

```xml
<server description="app-server">
    <featureManager>
        <feature>servlet-6.0</feature>
        <feature>restfulWS-3.1</feature>
        <feature>persistence-3.1</feature>
        <feature>cdi-4.0</feature>
        <feature>localConnector-1.0</feature>
    </featureManager>
    <httpEndpoint id="defaultHttpEndpoint" httpPort="9080" httpsPort="9443"/>
</server>
```
