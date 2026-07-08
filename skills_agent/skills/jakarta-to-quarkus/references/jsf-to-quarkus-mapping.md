# JSF/Facelets → Quarkus Migration

## The Problem
Jakarta EE supports Jakarta Faces (JSF) natively via Mojarra. If the Jakarta app
uses `.xhtml` Facelets pages, you must choose a migration strategy.

## Option A: quarkus-faces (Recommended for complex JSF apps)
Add the Quarkus Faces extension:
```xml
<dependency>
  <groupId>io.quarkiverse.faces</groupId>
  <artifactId>quarkus-faces</artifactId>
  <version>4.0.0</version>
</dependency>
```
**IMPORTANT**: Use `4.0.0` — do NOT invent or guess version numbers. If unsure, search Maven Central for the latest available version. Never add JCenter or Bintray repositories — they are shut down since 2021.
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
