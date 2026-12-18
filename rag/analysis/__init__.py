"""Re-analysis (spec section 6.3, phase 3): new cuts of the H1, H2, H3 and H7 analyses on request.

  recipes.py  eight named, parameterised recipes on the released panels; with default parameters each
              reproduces its notebook's published numbers (REPRODUCES, checked by the tests)
  sandbox.py  runs a recipe in a separate, locked-down process, with time, memory and access limits
  worker.py   that process: limits itself, then refuses network, processes, native code, writes and
              reads outside its folders; never imported by the serving process
  charts.py   a recipe's chart, drawn inside the sandbox

The agent reaches them through the run_analysis tool (rag/tools/toolset.py).
"""
