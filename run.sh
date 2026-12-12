#!/usr/bin/env bash
# Den daglige jobben. Startes av anbudsvakt-jobb.timer, eller for hånd: ./run.sh
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"

mkdir -p data/logs
exec 9> data/.jobb.lock
flock -n 9 || { echo "Jobben kjører allerede."; exit 1; }
exec > >(tee -a "data/logs/$(TZ=Europe/Oslo date +%F).log") 2>&1
echo "=== $(TZ=Europe/Oslo date '+%F %T')"

oppdrag="$(python3 job.py start)" || exit 1

# MCP-oppsettet (claude mcp add) henter nøkkelen herfra.
ANBUD_API_KEY="$(python3 -c 'import felles; print(felles.les_env("ANBUD_API_KEY"))')"
export ANBUD_API_KEY
# Bare anbudsregisteret: ikke Google Drive og andre koblinger fra claude.ai. Ikke noe minne mellom kjøringer.
export ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
export MAX_MCP_OUTPUT_TOKENS=60000   # plass til 100 anbud i ett svar

# --tools: Claude har ingen Bash. dontAsk: alt som ikke er tillatt under, blir avvist.
# --allowedTools: Claude kan bare skrive i data/inbox/. job.py kontrollerer og lagrer treffene etterpå.
printf '%s\n\n%s\n' "$(cat job_prompt.md)" "$oppdrag" | timeout 45m claude -p \
    --model sonnet \
    --settings job_settings.json \
    --permission-mode dontAsk \
    --tools "Read,Write,Edit" \
    --allowedTools "mcp__anbudsregisteret" "Read(./data/**)" "Edit(./data/inbox/**)" \
    --no-session-persistence 9>&-

python3 job.py slutt $?
