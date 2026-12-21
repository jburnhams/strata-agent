"""Etch's narrow HTTP-to-authoring boundary.

Etch owns its pictures, specs and approval. This package only turns an Etch drawing request into an existing
authoring run (`diagram_svg` or `diagram_shapes`) and reports that run back; it adds no renderer, queue or worker
change. Disabled unless `etch-service.json` in the app home enables it with a bearer token and allowed free models.
"""
