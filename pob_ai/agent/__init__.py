"""Path of Building for a language model: tools to look things up, set a build up, search and inspect.

The tools are independent of how a model is reached. ``create_toolbox`` gives them as plain Python;
``pob_ai.agent.mcp_server`` serves them over the Model Context Protocol (``python -m pob_ai.agent``).
"""

from .instructions import DESIGN_PROMPT, INSTRUCTIONS
from .toolbox import Tool, Toolbox, ToolError
from .tools import create_toolbox, default_out_dir

__all__ = [
    "DESIGN_PROMPT",
    "INSTRUCTIONS",
    "Tool",
    "ToolError",
    "Toolbox",
    "create_toolbox",
    "default_out_dir",
]
