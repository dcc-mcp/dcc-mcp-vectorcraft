from dcc_mcp_core.skill import skill_entry

from dcc_mcp_vectorcraft.server import dispatch


@skill_entry
def main(**params):
    return dispatch("native_describe", **params)
