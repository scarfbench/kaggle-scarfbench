# JSF/Facelets → Quarkus Migration

## The Problem
Spring Boot projects using JoinFaces or Spring's JSF integration have Spring-specific
entries in `faces-config.xml` and Spring-managed EL resolution. These MUST be removed
or replaced when migrating to Quarkus, or the app will crash at runtime with
`ClassNotFoundException: org.springframework.web.jsf.el.SpringBeanFacesELResolver`.

## Critical: Clean faces-config.xml

Before migrating JSF to Quarkus, locate and audit `src/main/resources/META-INF/faces-config.xml`.

**Remove** these Spring-specific entries:
- `<el-resolver>org.springframework.web.jsf.el.SpringBeanFacesELResolver</el-resolver>` — CDI handles EL resolution natively in Quarkus; no `<el-resolver>` entry is needed.
- Any `<el-resolver>` referencing `org.springframework.*` classes.

**Keep** these framework-neutral entries:
- PrimeFaces action listeners, navigation handlers, view handlers (e.g., `org.primefaces.application.*`).

Example cleaned `faces-config.xml`:
```xml
<?xml version="1.0" encoding="UTF-8"?>
<faces-config xmlns="http://xmlns.jcp.org/xml/ns/javaee"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="2.3"
  xsi:schemaLocation="http://xmlns.jcp.org/xml/ns/javaee
  http://xmlns.jcp.org/xml/ns/javaee/web-facesconfig_2_3.xsd">
  <application>
    <action-listener>org.primefaces.application.DialogActionListener</action-listener>
    <navigation-handler>org.primefaces.application.DialogNavigationHandler</navigation-handler>
    <view-handler>org.primefaces.application.DialogViewHandler</view-handler>
  </application>
</faces-config>
```

## Option A: quarkus-faces (Recommended for complex JSF apps)
Add the Quarkus Faces extension:
```xml
<dependency>
  <groupId>io.quarkiverse.faces</groupId>
  <artifactId>quarkus-faces</artifactId>
  <version>4.x</version>
</dependency>
```
This brings in Mojarra + PrimeFaces integration. Configure in `application.properties`:
```properties
quarkus.faces.url-patterns=*.xhtml
```

**CRITICAL**: Without this extension, all `.xhtml` pages will return "Resource not found" / 404 at runtime. The Quarkus startup log will show `Installed features: [...]` WITHOUT `faces`. You MUST verify `faces` appears in the installed features list after adding the extension.

## Option B: Rewrite to Qute Templates
For simpler apps, convert JSF views to Quarkus Qute templates:
- `.xhtml` → `.html` in `src/main/resources/templates/`
- `#{bean.property}` → `{bean.property}` (Qute expression)
- `<h:form>` → `<form action="{uribase:/endpoint}">`
- `<h:inputText>` → `<input type="text" name="field">`
- `<h:commandButton>` → `<button type="submit">`
- `<h:dataTable>` → `{#each items}` loop
- `@Named` / `@ViewScoped` beans → `@Path` JAX-RS resource + `@Template`

## Critical: Preserve HTML Structure
Playwright smoke tests check for EXACT element labels, form structure, and text.
When rewriting JSF→Qute, you must produce identical HTML output:
- Same form field names and IDs
- Same button labels ("Set Timer", "Send", etc.)
- Same error messages (exact text, not paraphrased)
- Same page structure and element hierarchy

## CDI Beans → JAX-RS Resources
- `@Named("beanName")` + `@ViewScoped` → `@Path("/beanName")` JAX-RS resource
- `@Named` + `@RequestScoped` → `@Path` + `@RequestScoped` JAX-RS resource
- JSF action methods (`public String action()`) → `@POST` JAX-RS method returning redirect or template

## Navigation Rules
JSF `faces-config.xml` navigation rules → `return Response.seeOther(URI.create("/result")).build()` from JAX-RS methods.

## Verification
After migration, verify no Spring references remain in faces-config.xml:
```bash
grep -r "springframework\|SpringBean" src/main/resources/META-INF/faces-config.xml
```
If matches are found, remove the Spring EL resolver entry. CDI handles EL resolution in Quarkus natively.
