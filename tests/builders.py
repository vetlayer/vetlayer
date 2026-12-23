"""Small builders for tool surfaces held in memory."""

from vetlayer.surface import Surface, Tool


def tool(name="t", description="", properties=None, required=None, annotations=None, **schema):
    """A tool with an object input schema; `properties` and `required` are left out when None."""
    schema_dict = {"type": "object", **schema}
    if properties is not None:
        schema_dict["properties"] = properties
    if required is not None:
        schema_dict["required"] = required
    return Tool(
        name=name, description=description, inputSchema=schema_dict, annotations=annotations
    )


def surface(*tools):
    return Surface(tools=list(tools))
