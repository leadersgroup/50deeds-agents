FROM nousresearch/hermes-agent:v1.0.0

USER root

# jq is used by the dispatch CLI to build/parse JSON safely.
RUN apt-get update \
    && apt-get install -y --no-install-recommends jq \
    && rm -rf /var/lib/apt/lists/*

# Hermes v0.23 dropped PyYAML from its venv; bootstrap's config step imports yaml.
RUN /opt/hermes/.venv/bin/python -m ensurepip --upgrade && /opt/hermes/.venv/bin/python -m pip install --no-cache-dir pyyaml

# The resend-email-platform plugin imports `env_bool` from Hermes' utils, which
# v0.23 renamed (env_var_enabled / is_truthy_value), so the plugin failed to
# load ("cannot import name 'env_bool'"). Add a compatible env_bool back. It is
# only appended when missing, so a Hermes upgrade that has one keeps its own.
# Hermes 1.0 turned utils.py into a utils/ package, so the shim goes into
# utils/__init__.py there (utils.py on older images). It imports what it needs
# itself, since the package __init__ does not import os.
RUN U=/opt/hermes/utils/__init__.py; [ -f "$U" ] || U=/opt/hermes/utils.py; \
    test -f "$U" \
    && { grep -q '^def env_bool' "$U" || printf '%s\n' '' \
      '' \
      'def env_bool(name: str, default: bool = False) -> bool:' \
      '    """Compatibility shim (50deeds-agents image): True when env var `name` is truthy; `default` when unset or blank."""' \
      '    import os as _os' \
      '    value = _os.getenv(name)' \
      '    if value is None or not str(value).strip():' \
      '        return bool(default)' \
      '    return is_truthy_value(value, default=bool(default))' \
      >> "$U"; } \
    && /opt/hermes/.venv/bin/python -c "import sys; sys.path.insert(0, '/opt/hermes'); import os; os.environ['X_T']='yes'; from utils import env_bool; assert env_bool('X_T') and not env_bool('X_UNSET') and env_bool('X_UNSET', True); print('utils.env_bool ok')"
# Agent Python libraries (see requirements-agents.txt). Installed into their
# own directory and appended to the Hermes venv's import path with a .pth
# file: Hermes' own packages still win on any version conflict, and the
# agents' default `python3` can import these with no install step. This keeps
# ~1 GB of per-agent virtualenvs and download caches off the volume.
COPY requirements-agents.txt /usr/local/share/50deeds/requirements-agents.txt
RUN /opt/hermes/.venv/bin/python -m pip install --no-cache-dir \
        --target /opt/50deeds/pylibs \
        -r /usr/local/share/50deeds/requirements-agents.txt \
    && /opt/hermes/.venv/bin/python -c "import sysconfig, pathlib; pathlib.Path(sysconfig.get_paths()['purelib'], '50deeds-agents.pth').write_text('/opt/50deeds/pylibs\n')" \
    && /opt/hermes/.venv/bin/python -c "import pillow_heif, pymupdf, pymupdf4llm, onnxruntime, numpy, PIL, docx, lxml, tabulate, networkx, googleapiclient, google.auth, google_auth_oauthlib, requests, openpyxl, yaml; print('agent libs ok: pymupdf', pymupdf.__version__, 'onnxruntime', onnxruntime.__version__)"

# Baked into the image so every deploy is reproducible. The bootstrap copies
# these onto the volume on first boot and never overwrites them afterwards,
# so personas can be edited live over `railway ssh` without a redeploy.
COPY souls/           /usr/local/share/50deeds/souls/
COPY dispatch         /usr/local/share/50deeds/dispatch
COPY sync-staff       /usr/local/share/50deeds/sync-staff
COPY agents.map       /usr/local/share/50deeds/agents.map
COPY staff.csv        /usr/local/share/50deeds/staff.csv
COPY google-access.map /usr/local/share/50deeds/google-access.map
COPY google-share     /usr/local/share/50deeds/google-share
COPY hermes-skills/    /usr/local/share/50deeds/skills/
COPY tools/skill_diff.py /usr/local/share/50deeds/skill_diff.py
COPY bootstrap.sh     /usr/local/bin/hermes-bootstrap

RUN chmod 0755 /usr/local/bin/hermes-bootstrap \
               /usr/local/share/50deeds/dispatch \
               /usr/local/share/50deeds/sync-staff \
               /usr/local/share/50deeds/google-share

# Do NOT set ENTRYPOINT — s6-overlay's /init must stay in the chain. It runs
# as root to chown the volume, then drops every service to the hermes user.
USER hermes
