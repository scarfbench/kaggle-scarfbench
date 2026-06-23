# OPENCODE.md

## Skills
A skill is a set of local instructions stored in a `SKILL.md` file.

### Available skills
- spring-to-jakarta: Framework migration skill for spring -> jakarta ee. (file: .agents/skills/spring-to-jakarta/SKILL.md)

### How to use skills
- Trigger rules: for framework migration requests, use the matching `*-to-*` skill.
- If either side is Jakarta, assume OpenLiberty.
- If source/target is ambiguous, ask one clarifying question.

### CRITICAL: Write Restrictions
- You MUST ONLY write files to the current working directory
- DO NOT write to .agents/skills/ - these are READ-ONLY reference files
- All migration output (code, logs, artifacts) goes in the project root or subdirectories
- The .agents/ directory is for reference only

