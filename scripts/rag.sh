#!/bin/zsh
# limud RAG client — wrapper around http://127.0.0.1:8100
# Usage:
#   rag.sh health
#   rag.sh ingest <file> <course_id> <course_name> [category] [document_id]
#   rag.sh query "<query>" [course_id] [top_k]
set -euo pipefail

RAG_URL="${RAG_URL:-http://127.0.0.1:8100}"
RAG_API_KEY="${RAG_API_KEY:-}"

auth_header=()
[[ -n "$RAG_API_KEY" ]] && auth_header=(-H "Authorization: Bearer ${RAG_API_KEY}")

cmd="${1:-help}"
shift || true

case "$cmd" in
  health)
    curl -fsS -m 10 "$RAG_URL/health"
    echo
    ;;
  query)
    q="${1:?query text required}"
    course_id="${2:-}"
    top_k="${3:-5}"
    body=$(python3 -c '
import json,sys
q, course_id, top_k = sys.argv[1], sys.argv[2], int(sys.argv[3])
b = {"query": q, "top_k": top_k}
if course_id: b["course_id"] = course_id
print(json.dumps(b, ensure_ascii=False))
' "$q" "$course_id" "$top_k")
    curl -fsS -m 60 -X POST "$RAG_URL/query" \
      -H 'Content-Type: application/json' "${auth_header[@]}" \
      -d "$body" | python3 -m json.tool
    ;;
  ingest)
    file="${1:?file path required}"
    course_id="${2:?course_id required}"
    course_name="${3:?course_name required}"
    category="${4:-lecture}"
    document_id="${5:-}"
    args=(-F "file=@${file}" -F "course_id=${course_id}" -F "course_name=${course_name}" -F "category=${category}")
    [[ -n "$document_id" ]] && args+=(-F "document_id=${document_id}")
    curl -fsS -m 120 -X POST "$RAG_URL/ingest" "${auth_header[@]}" "${args[@]}"
    echo
    ;;
  ingest-text)
    # rag.sh ingest-text "<text>" <course_id> <course_name> [category] [document_id] [filename]
    text="${1:?text required}"
    course_id="${2:?course_id required}"
    course_name="${3:?course_name required}"
    category="${4:-lecture}"
    document_id="${5:-}"
    filename="${6:-manual.txt}"
    body=$(python3 -c '
import json,sys
text, course_id, course_name, category, document_id, filename = sys.argv[1:7]
b = {"text": text, "course_id": course_id, "course_name": course_name,
     "category": category, "filename": filename}
if document_id: b["document_id"] = document_id
print(json.dumps(b, ensure_ascii=False))
' "$text" "$course_id" "$course_name" "$category" "$document_id" "$filename")
    curl -fsS -m 120 -X POST "$RAG_URL/ingest" \
      -H 'Content-Type: application/json' "${auth_header[@]}" \
      -d "$body"
    echo
    ;;
  *)
    echo "Usage: rag.sh health|query|ingest|ingest-text" >&2
    exit 1
    ;;
esac
