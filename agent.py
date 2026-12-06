"""agent.py - agen LangChain (Jalur A) untuk sistem terpadu.

Sejak integrasi, agen tidak lagi memanggil move_file secara langsung. Tool-nya:
analyze_file_content (klasifikasi isi Jalur B), classify_by_extension, dan
propose_move (mencatat usulan / dry-run). Definisinya ada di integrated.py.
"""
from integrated import DEFAULT_MODEL, build_agent, get_agent, make_agent_llm  # noqa: F401

llm = make_agent_llm(DEFAULT_MODEL)
agent = get_agent(DEFAULT_MODEL)
