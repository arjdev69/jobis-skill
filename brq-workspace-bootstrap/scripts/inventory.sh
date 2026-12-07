#!/usr/bin/env bash
set -u

export GH_PROMPT_DISABLED=1
export GH_NO_UPDATE_NOTIFIER=1
export GIT_TERMINAL_PROMPT=0

print_usage_and_exit() {
  printf '%s\n' "$1" >&2
  printf 'usage: inventory.sh --root <absolute path> --owner <github login> [--branch main] [--visibility private|internal|public] <repo> [<repo> ...]\n' >&2
  exit 2
}

to_lower() {
  printf '%s' "$1" | tr 'A-Z' 'a-z'
}

strip_trailing_slashes() {
  local value="$1"
  while [ "${#value}" -gt 1 ] && [ "${value%/}" != "$value" ]; do
    value=${value%/}
  done
  printf '%s' "$value"
}

resolve_physical_dir() {
  (cd -P "$1" 2>/dev/null && pwd)
}

git_toplevel_of() {
  git -C "$1" rev-parse --show-toplevel 2>/dev/null
}

mask_credentials_in_url() {
  printf '%s' "$1" | sed -E -e 's|^(https?://)[^/]*@|\1***@|' -e 's|^(ssh://)[^/@]*:[^/]*@|\1***@|'
}

mask_tokens_in_text() {
  sed -E -e 's/github_pat_[A-Za-z0-9_]+/***/g' -e 's/gh[pousr]_[A-Za-z0-9]+/***/g'
}

owner_repo_from_origin() {
  local normalized path
  normalized=$(to_lower "$1")
  normalized=$(strip_trailing_slashes "$normalized")
  normalized=${normalized%.git}
  normalized=$(strip_trailing_slashes "$normalized")
  case "$normalized" in
    https://*@github.com/*) path=${normalized#*@github.com/} ;;
    https://github.com/*) path=${normalized#https://github.com/} ;;
    git@github.com:*) path=${normalized#git@github.com:} ;;
    ssh://*@github.com/*) path=${normalized#*@github.com/} ;;
    *) return 1 ;;
  esac
  case "$path" in
    ""|/*|*/|*/*/*) return 1 ;;
    */*) printf '%s' "$path" ;;
    *) return 1 ;;
  esac
}

detect_root_state() {
  local resolved toplevel ancestor ancestor_resolved ancestor_toplevel
  ROOT_DETAIL="-"
  ROOT_RESOLVED=""
  if [ -e "$ROOT_CLEAN" ] || [ -L "$ROOT_CLEAN" ]; then
    if [ ! -d "$ROOT_CLEAN" ]; then
      ROOT_STATE="nao-diretorio"
      return
    fi
    resolved=$(resolve_physical_dir "$ROOT_CLEAN")
    ROOT_RESOLVED=$resolved
    toplevel=$(git_toplevel_of "$resolved")
    if [ $? -eq 0 ] && [ -n "$toplevel" ]; then
      ROOT_STATE="em-repo-git"
      ROOT_DETAIL=$toplevel
      return
    fi
    ROOT_STATE="existe"
    if [ "$resolved" != "$ROOT_CLEAN" ]; then
      ROOT_DETAIL=$resolved
    fi
    return
  fi
  ancestor=$(dirname "$ROOT_CLEAN")
  while [ ! -d "$ancestor" ]; do
    ancestor=$(dirname "$ancestor")
  done
  ancestor_resolved=$(resolve_physical_dir "$ancestor")
  ancestor_toplevel=$(git_toplevel_of "$ancestor_resolved")
  if [ $? -eq 0 ] && [ -n "$ancestor_toplevel" ]; then
    ROOT_STATE="ausente-em-repo-git"
    ROOT_DETAIL="ancestor=$ancestor_resolved;toplevel=$ancestor_toplevel"
  else
    ROOT_STATE="ausente"
    ROOT_DETAIL="ancestor=$ancestor_resolved"
  fi
}

classify_local() {
  local candidate="$ROOT_RESOLVED/$1" target toplevel toplevel_resolved
  LOCAL_PATH=$candidate
  if [ -L "$candidate" ]; then
    if [ ! -d "$candidate" ]; then
      LOCAL="symlink-fora"
      return
    fi
    target=$(resolve_physical_dir "$candidate")
    case "$target" in
      "$ROOT_RESOLVED"/*) LOCAL_PATH=$target ;;
      *) LOCAL="symlink-fora"; return ;;
    esac
  elif [ ! -e "$candidate" ]; then
    LOCAL="ausente"
    return
  elif [ ! -d "$candidate" ]; then
    LOCAL="arquivo"
    return
  fi
  if [ -z "$(ls -A "$LOCAL_PATH" 2>/dev/null)" ]; then
    LOCAL="vazio"
    return
  fi
  toplevel=$(git_toplevel_of "$LOCAL_PATH")
  if [ $? -eq 0 ] && [ -n "$toplevel" ]; then
    toplevel_resolved=$(resolve_physical_dir "$toplevel")
    if [ "$toplevel_resolved" = "$(resolve_physical_dir "$LOCAL_PATH")" ]; then
      LOCAL="git"
    else
      LOCAL="git-aninhado"
    fi
    return
  fi
  if [ -e "$LOCAL_PATH/.git" ]; then
    LOCAL="git"
  else
    LOCAL="pasta-com-arquivos"
  fi
}

collect_git_facts() {
  local repo="$1" raw_origin expected actual branch count
  ORIGIN="-"; ORIGIN_MATCH="-"; BRANCH="-"; UPSTREAM="-"; DIRTY="-"; COMMITS="-"
  raw_origin=$(git -C "$LOCAL_PATH" remote get-url origin 2>/dev/null)
  if [ $? -eq 0 ] && [ -n "$raw_origin" ]; then
    ORIGIN=$(mask_credentials_in_url "$raw_origin")
    expected=$(to_lower "$OWNER/$repo")
    actual=$(owner_repo_from_origin "$raw_origin")
    if [ $? -eq 0 ] && [ "$actual" = "$expected" ]; then
      ORIGIN_MATCH="sim"
    else
      ORIGIN_MATCH="nao"
    fi
  fi
  branch=$(git -C "$LOCAL_PATH" branch --show-current 2>/dev/null)
  if [ -n "$branch" ]; then
    BRANCH=$branch
  else
    BRANCH="detached"
  fi
  UPSTREAM=$(git -C "$LOCAL_PATH" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null)
  if [ $? -ne 0 ] || [ -z "$UPSTREAM" ]; then
    UPSTREAM="-"
  fi
  DIRTY=$(git --no-optional-locks -C "$LOCAL_PATH" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
  count=$(git -C "$LOCAL_PATH" rev-list --count HEAD 2>/dev/null)
  if [ $? -eq 0 ] && [ -n "$count" ]; then
    COMMITS=$count
  else
    COMMITS="0"
  fi
}

classify_gh_failure() {
  local lowered owner_repo_lowered repo_lowered
  lowered=$(to_lower "$1")
  owner_repo_lowered=$(to_lower "$OWNER/$2")
  repo_lowered=$(to_lower "$2")
  lowered=${lowered//"$owner_repo_lowered"/}
  lowered=${lowered//"$repo_lowered"/}
  case "$lowered" in
    *saml*|*"single sign-on"*) REMOTE="erro-sso" ;;
    *"rate limit"*) REMOTE="erro-rate-limit" ;;
    *"could not resolve to a repository"*|*"http 404"*) REMOTE="nao-encontrado" ;;
    *"http 401"*|*"gh auth login"*|*"not logged"*|*authentication*) REMOTE="erro-auth" ;;
    *"http 403"*|*forbidden*|*permission*) REMOTE="erro-permissao" ;;
    *"could not resolve host"*|*"no such host"*|*"dial tcp"*|*timeout*|*"timed out"*|*connection*|*network*) REMOTE="erro-rede" ;;
    *) REMOTE="erro-desconhecido" ;;
  esac
}

boolean_to_sim_nao() {
  case "$1" in
    true) printf 'sim' ;;
    false) printf 'nao' ;;
    *) printf -- '-' ;;
  esac
}

query_remote() {
  local repo="$1" combined status result visibility default_branch archived empty first_line
  REMOTE="-"; VISIBILITY="-"; DEFAULT_BRANCH="-"; ARCHIVED="-"; EMPTY="-"
  combined=$(gh repo view "$OWNER/$repo" --json nameWithOwner,visibility,defaultBranchRef,url,isArchived,isEmpty --jq '[.visibility, (.defaultBranchRef.name // ""), (.isArchived|tostring), (.isEmpty|tostring)] | join("|")' 2>&1)
  status=$?
  if [ $status -eq 0 ]; then
    result=$(printf '%s\n' "$combined" | tail -n 1)
    IFS='|' read -r visibility default_branch archived empty <<< "$result"
    if [ -z "$visibility" ]; then
      REMOTE="erro-desconhecido"
      printf '%s: unexpected gh output\n' "$repo" >&2
      return
    fi
    REMOTE="existe"
    VISIBILITY=$(to_lower "$visibility")
    if [ -n "$default_branch" ]; then
      DEFAULT_BRANCH=$default_branch
    fi
    ARCHIVED=$(boolean_to_sim_nao "$archived")
    EMPTY=$(boolean_to_sim_nao "$empty")
    return
  fi
  classify_gh_failure "$combined" "$repo"
  first_line=$(printf '%s\n' "$combined" | head -n 1 | mask_tokens_in_text)
  printf '%s: %s\n' "$repo" "$first_line" >&2
}

decide_action() {
  case "$ROOT_STATE" in
    em-repo-git|ausente-em-repo-git|nao-diretorio) ACTION="bloqueado:raiz-$ROOT_STATE"; return ;;
  esac
  case "$LOCAL" in
    arquivo|symlink-fora|git-aninhado|pasta-com-arquivos) ACTION="bloqueado:local-$LOCAL"; return ;;
  esac
  case "$REMOTE" in
    erro-*) ACTION="bloqueado:remoto-$REMOTE"; return ;;
  esac
  if [ "$REMOTE" = "existe" ]; then
    if [ "$ARCHIVED" = "sim" ]; then
      ACTION="bloqueado:remoto-arquivado"; return
    fi
    if [ "$VISIBILITY" != "$EXPECTED_VISIBILITY" ]; then
      ACTION="bloqueado:visibilidade-$VISIBILITY"; return
    fi
    if [ "$EMPTY" = "nao" ] && [ "$DEFAULT_BRANCH" != "$EXPECTED_BRANCH" ]; then
      ACTION="bloqueado:branch-padrao-$DEFAULT_BRANCH"; return
    fi
  fi
  if [ "$LOCAL" = "git" ] && [ "$ORIGIN" != "-" ] && [ "$ORIGIN_MATCH" = "nao" ]; then
    ACTION="bloqueado:origin-divergente"; return
  fi
  if [ "$REMOTE" = "nao-encontrado" ]; then
    case "$LOCAL" in
      ausente|vazio) ACTION="criar-remoto"; return ;;
      git) ACTION="bloqueado:local-sem-remoto"; return ;;
    esac
  fi
  if [ "$REMOTE" = "existe" ]; then
    case "$LOCAL" in
      ausente|vazio)
        if [ "$EMPTY" = "sim" ]; then
          ACTION="clonar+inicializar"
        else
          ACTION="clonar"
        fi
        return
        ;;
      git)
        if [ "$ORIGIN" = "-" ]; then
          ACTION="bloqueado:origin-ausente"; return
        fi
        if [ "$ORIGIN_MATCH" = "sim" ]; then
          if [ "$EMPTY" = "sim" ] && [ "$COMMITS" = "0" ]; then
            ACTION="inicializar"
          elif [ "$EMPTY" = "sim" ]; then
            ACTION="bloqueado:historico-local-nao-publicado"
          else
            ACTION="reusar"
          fi
          return
        fi
        ;;
    esac
  fi
  ACTION="bloqueado:indeterminado"
}

ROOT=""
OWNER=""
EXPECTED_BRANCH="main"
EXPECTED_VISIBILITY="private"
REPOS=()
REPO_COUNT=0

while [ $# -gt 0 ]; do
  case "$1" in
    --root|--owner|--branch|--visibility)
      [ $# -ge 2 ] || print_usage_and_exit "missing value for $1"
      case "$1" in
        --root) ROOT=$2 ;;
        --owner) OWNER=$2 ;;
        --branch) EXPECTED_BRANCH=$2 ;;
        --visibility) EXPECTED_VISIBILITY=$(to_lower "$2") ;;
      esac
      shift 2
      ;;
    --)
      shift
      while [ $# -gt 0 ]; do
        REPOS[$REPO_COUNT]=$1
        REPO_COUNT=$((REPO_COUNT + 1))
        shift
      done
      ;;
    -*) print_usage_and_exit "unknown option: $1" ;;
    *)
      REPOS[$REPO_COUNT]=$1
      REPO_COUNT=$((REPO_COUNT + 1))
      shift
      ;;
  esac
done

[ -n "$ROOT" ] || print_usage_and_exit "missing --root"
case "$ROOT" in
  /*) ;;
  *) print_usage_and_exit "--root must be an absolute path" ;;
esac
[ -n "$OWNER" ] || print_usage_and_exit "missing --owner"
OWNER_PATTERN='^[A-Za-z0-9._-]{1,100}$'
[[ $OWNER =~ $OWNER_PATTERN ]] || print_usage_and_exit "invalid --owner"
[ -n "$EXPECTED_BRANCH" ] || print_usage_and_exit "empty --branch"
case "$EXPECTED_VISIBILITY" in
  private|internal|public) ;;
  *) print_usage_and_exit "invalid --visibility" ;;
esac
[ "$REPO_COUNT" -gt 0 ] || print_usage_and_exit "no repositories given"

REPO_PATTERN='^[A-Za-z0-9._-]{1,100}$'
index=0
while [ $index -lt $REPO_COUNT ]; do
  candidate_repo=${REPOS[$index]}
  [[ $candidate_repo =~ $REPO_PATTERN ]] || print_usage_and_exit "invalid repository name: $candidate_repo"
  if [ "$candidate_repo" = "." ] || [ "$candidate_repo" = ".." ]; then
    print_usage_and_exit "invalid repository name: $candidate_repo"
  fi
  index=$((index + 1))
done

for required_command in git gh; do
  if ! command -v "$required_command" >/dev/null 2>&1; then
    printf 'required command not found on PATH: %s\n' "$required_command" >&2
    exit 3
  fi
done

ROOT_CLEAN=$(strip_trailing_slashes "$ROOT")
detect_root_state

printf '#raiz\t%s\t%s\t%s\n' "$ROOT" "$ROOT_STATE" "$ROOT_DETAIL"
printf 'repo\tlocal\torigin\torigin_confere\tbranch\tupstream\tsujos\tcommits\tremoto\tvisibilidade\tbranch_padrao\tarquivado\tvazio\tacao\n'

index=0
while [ $index -lt $REPO_COUNT ]; do
  repo=${REPOS[$index]}
  index=$((index + 1))

  LOCAL="-"; LOCAL_PATH=""
  ORIGIN="-"; ORIGIN_MATCH="-"; BRANCH="-"; UPSTREAM="-"; DIRTY="-"; COMMITS="-"

  case "$ROOT_STATE" in
    existe|em-repo-git) classify_local "$repo" ;;
    ausente|ausente-em-repo-git) LOCAL="ausente" ;;
  esac
  if [ "$LOCAL" = "git" ]; then
    collect_git_facts "$repo"
  fi

  query_remote "$repo"
  decide_action

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$repo" "$LOCAL" "$ORIGIN" "$ORIGIN_MATCH" "$BRANCH" "$UPSTREAM" "$DIRTY" "$COMMITS" \
    "$REMOTE" "$VISIBILITY" "$DEFAULT_BRANCH" "$ARCHIVED" "$EMPTY" "$ACTION"
done

exit 0
