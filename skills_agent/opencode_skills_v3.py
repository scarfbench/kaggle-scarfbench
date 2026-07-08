import base64
import shlex
import tarfile
from io import BytesIO
from pathlib import Path

from harbor.agents.installed.base import with_prompt_template
from harbor.agents.installed.opencode import OpenCode
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

# Vendored from harbor-0.9's harbor.agents.installed.opencode_skills.agent so the
# `opencode-skills-v3` behaviour ships with kaggle-scarfbench and runs against the
# committed harbor-0.15.0 wheel (which no longer registers this agent).  The only
# change from the 0.9 original is that AgentName.OPENCODE_SKILLS_V3 (removed in
# 0.15.0) is replaced with the literal agent name.
_AGENT_NAME = "opencode-skills-v3"

_SKILLS_DIR = Path(__file__).parent / "skills"

# Size of each chunk written to the temp file via a single ``echo`` call.
# Must stay well under the DinD container's ARG_MAX.  4 KB leaves plenty
# of headroom for the surrounding shell / docker compose exec overhead.
_CHUNK_SIZE = 4 * 1024

_FRAMEWORK_TO_PAIR_KEY: dict[tuple[str, str], str] = {
    ("Jakarta EE", "Quarkus"): "jakarta-to-quarkus",
    ("Jakarta EE", "Spring"): "jakarta-to-spring",
    ("Quarkus", "Jakarta EE"): "quarkus-to-jakarta",
    ("Quarkus", "Spring"): "quarkus-to-spring",
    ("Spring", "Jakarta EE"): "spring-to-jakarta",
    ("Spring", "Quarkus"): "spring-to-quarkus",
}


class OpenCodeSkillsV3(OpenCode):
    """OpenCode agent with bundled scarfbench-v3 migration skills.

    Behaves identically to ``opencode`` but injects the appropriate migration
    skill into the container at runtime based on ``framework_from`` /
    ``framework_to``.  This allows running against the ``scarfbench`` dataset
    (which omits ``environment/skills/``) and producing the same result as
    ``opencode`` against ``scarfbench-v3``.
    """

    SUPPORTS_ATIF: bool = True

    def __init__(
        self,
        *args,
        skills_pair: str | None = None,
        framework_from: str | None = None,
        framework_to: str | None = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.skills_pair = skills_pair
        self.framework_from = framework_from
        self.framework_to = framework_to

    @staticmethod
    def name() -> str:
        return _AGENT_NAME

    def _resolve_skill_pair(self) -> str | None:
        if self.skills_pair:
            return self.skills_pair
        if self.framework_from and self.framework_to:
            return _FRAMEWORK_TO_PAIR_KEY.get((self.framework_from, self.framework_to))
        return None

    async def _inject_tar(
        self,
        environment: BaseEnvironment,
        b64: str,
        dest: str,
    ) -> None:
        """Write a base64-encoded tar into the container and extract it.

        For small payloads (under 4 KB), a single ``echo | base64 -d | tar``
        works.  For anything larger, we split the base64 into 4 KB chunks and
        write them to a temp file inside the container via ``echo '...' >> /tmp/file``
        (each chunk is small enough to stay well under any ARG_MAX), then
        decode the file and extract.
        """
        if len(b64) <= _CHUNK_SIZE:
            await self.exec_as_agent(
                environment,
                command=(
                    f"mkdir -p {shlex.quote(dest)} && "
                    f"echo {b64} | base64 -d | tar xz -C {shlex.quote(dest)}"
                ),
            )
            return

        tmp_file = "/tmp/_harbor_inject.b64"

        # Truncate the file first.
        await self.exec_as_agent(environment, command=f"rm -f {tmp_file}")

        # Write in 4 KB chunks, appending each one.
        for i in range(0, len(b64), _CHUNK_SIZE):
            chunk = b64[i : i + _CHUNK_SIZE]
            await self.exec_as_agent(environment, command=f"echo {chunk} >> {tmp_file}")

        # Decode from the file and extract.
        await self.exec_as_agent(
            environment,
            command=(
                f"mkdir -p {shlex.quote(dest)} && "
                f"base64 -d {tmp_file} | tar xz -C {shlex.quote(dest)} && "
                f"rm -f {tmp_file}"
            ),
        )

    def _build_register_skills_workdir_command(self) -> str | None:
        """Return a shell command that copies skills into the project workdir.

        Places skills at ``/app/.agents/skills/<skills_pair>/`` and makes them
        read-only, matching the original scarfbench-evals layout that opencode
        discovers via ``.agents/skills/*/SKILL.md`` scanning.
        """
        if not self.skills_dir:
            return None
        pair = self.skills_pair or "default"
        return (
            f"mkdir -p /app/.agents/skills/{shlex.quote(pair)} && "
            f"cp -r {shlex.quote(self.skills_dir)}/. /app/.agents/skills/{shlex.quote(pair)}/ && "
            f"chmod -R a-w /app/.agents/skills/{shlex.quote(pair)}"
        )

    def _build_opencode_md_command(self) -> str | None:
        """Return a shell command that writes an OPENCODE.md to the project dir.

        The file lists available skills and write restrictions, matching the
        convention used by scarfbench-evals.
        """
        if not self.framework_from or not self.framework_to:
            return None
        pair = self.skills_pair or "default"
        from_lower = self.framework_from.lower()
        to_lower = self.framework_to.lower()
        content = (
            f"# OPENCODE.md\n"
            f"\n"
            f"## Skills\n"
            f"A skill is a set of local instructions stored in a `SKILL.md` file.\n"
            f"\n"
            f"### Available skills\n"
            f"- {pair}: Framework migration skill for {from_lower} -> {to_lower}. "
            f"(file: .agents/skills/{pair}/SKILL.md)\n"
            f"\n"
            f"### How to use skills\n"
            f"- Trigger rules: for framework migration requests, use the matching `*-to-*` skill.\n"
            f"- If either side is Jakarta, assume OpenLiberty.\n"
            f"- If source/target is ambiguous, ask one clarifying question.\n"
            f"\n"
            f"### CRITICAL: Write Restrictions\n"
            f"- You MUST ONLY write files to the current working directory\n"
            f"- DO NOT write to .agents/skills/ - these are READ-ONLY reference files\n"
            f"- All migration output (code, logs, artifacts) goes in the project root or subdirectories\n"
            f"- The .agents/ directory is for reference only\n"
        )
        escaped = shlex.quote(content)
        return f"echo {escaped} > /app/OPENCODE.md"

    @with_prompt_template
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        pair = self._resolve_skill_pair()
        if pair:
            # Pack and inject skills tar into the container.
            skill_src = _SKILLS_DIR / pair
            if skill_src.is_dir():
                buf = BytesIO()
                with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                    tar.add(str(skill_src), arcname=pair)
                b64 = base64.b64encode(buf.getvalue()).decode()
                await self._inject_tar(environment, b64, "/skills")

            self.skills_dir = "/skills"
            self.skills_mode = "workdir"
            self.skills_pair = pair

            # Register skills in workdir and create OPENCODE.md
            workdir_cmd = self._build_register_skills_workdir_command()
            if workdir_cmd:
                await self.exec_as_agent(environment, command=workdir_cmd)

            opencode_md_cmd = self._build_opencode_md_command()
            if opencode_md_cmd:
                await self.exec_as_agent(environment, command=opencode_md_cmd)

        # Force the OpenAI-compatible chat/completions path.  harbor 0.9's base
        # OpenCode rewrote provider ``openai`` -> ``openai-compatible`` when a
        # custom OPENAI_BASE_URL was set, so opencode used /chat/completions
        # instead of the /responses API (which the Kaggle proxy mangles for
        # gemini tool calls — see proxy_shim.py signature handling).  harbor
        # 0.15 dropped that rewrite, so we reinstate it here.
        self._force_openai_compatible()

        await super().run(instruction, environment, context)

    def _force_openai_compatible(self) -> None:
        """Rewrite openai/* -> openai-compatible/* and register the provider.

        opencode's ``openai`` provider uses the /responses API under a custom
        base URL; ``openai-compatible`` uses /chat/completions.  The
        ``openai-compatible`` provider does not read OPENAI_API_KEY from the
        environment on its own — it needs ``options.apiKey`` (via the
        ``{env:VAR}`` syntax) and ``options.baseURL`` configured explicitly.
        0.15's ``_build_register_config_command`` only wires those for provider
        ``openai``, so we supply them via ``_opencode_config`` (deep-merged into
        the generated config by the base class).
        """
        base_url = self._get_env("OPENAI_BASE_URL")
        if not self.model_name or not base_url:
            return
        provider, _, model_id = self.model_name.partition("/")
        if provider != "openai" or not model_id:
            return

        self.model_name = f"openai-compatible/{model_id}"
        provider_cfg = {
            "options": {
                "baseURL": base_url,
                "apiKey": "{env:OPENAI_API_KEY}",
            },
            "models": {model_id: {}},
        }
        # Merge into any caller-supplied opencode_config without clobbering it.
        cfg = dict(self._opencode_config or {})
        providers = dict(cfg.get("provider") or {})
        existing = dict(providers.get("openai-compatible") or {})
        existing_opts = {**existing.get("options", {}), **provider_cfg["options"]}
        existing_models = {**existing.get("models", {}), **provider_cfg["models"]}
        providers["openai-compatible"] = {
            **existing,
            "options": existing_opts,
            "models": existing_models,
        }
        cfg["provider"] = providers
        self._opencode_config = cfg
