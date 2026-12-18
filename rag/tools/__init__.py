"""Tools the agent calls, each reading one store of a pinned, verified release (spec section 6.3).

Built (toolset.py; `Toolset(release, embedder).call(name, input)`; `tool_definitions()`):
  search_notes      -> notes index         get_chapter      -> chapter map (notes + claims)
  search_analysis   -> analysis index (notebook chunks; Thiel's quotations carry voice=thiel)
  find_data         -> catalog index (which table or figure holds the data)
  list_claims / get_claim -> claims registry (the only source of verdicts; final claims only)
  describe_table / query_table -> DuckDB results database (one read-only SELECT, no file or
                       network access, locked configuration, row cap, time limit)
  get_figure        -> figure caption and its file inside the release

  run_analysis      -> a named re-analysis recipe (rag/analysis) run in the sandbox on the release's
                       panels; results are a new analysis (voice new_analysis, no verdict), kept in
                       memory only, never written to the corpus or the registry; logged to audit by
                       recipe, parameters, result fingerprint and run time

No search_book: the book is out of scope. Every tool reads the release pinned for the
session (rag.release.open_release), never a CI candidate.
"""
from .toolset import TOOL_DEFINITIONS, ToolError, Toolset, tool_definitions

__all__ = ["TOOL_DEFINITIONS", "ToolError", "Toolset", "tool_definitions"]
