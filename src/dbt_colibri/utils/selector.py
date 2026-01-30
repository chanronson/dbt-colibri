# src/dbt_colibri/utils/selector.py
"""
Selector resolution for dbt models.

Supports:
- Exact model name match (e.g., "dim_orders")
- Tag selector (e.g., "tag:finance")
- Path selector (e.g., "path:models/marts")
"""

from typing import Dict, List, Optional


class SelectorError(Exception):
    """Raised when selector resolution fails."""
    pass


class NoMatchError(SelectorError):
    """Raised when selector matches no models."""
    pass


class AmbiguousMatchError(SelectorError):
    """Raised when selector matches multiple models."""

    def __init__(self, message: str, matches: List[str]):
        super().__init__(message)
        self.matches = matches


def resolve_single_model(manifest: dict, selector: str) -> dict:
    """
    Resolve a selector string to exactly one model node.

    Args:
        manifest: The dbt manifest dictionary
        selector: Selector string (model name, tag:X, or path:X)

    Returns:
        dict with keys: node_id, name, database, schema, relation_name, alias

    Raises:
        NoMatchError: If selector matches no models
        AmbiguousMatchError: If selector matches multiple models
    """
    selector = selector.strip()
    
    if not selector:
        raise NoMatchError("Empty selector provided")

    # Collect all model/snapshot nodes
    model_nodes = {
        node_id: node
        for node_id, node in manifest.get("nodes", {}).items()
        if node.get("resource_type") in ("model", "snapshot")
    }

    matches: List[str] = []

    # Determine selector type and find matches
    if selector.startswith("tag:"):
        tag_value = selector[4:].strip()
        matches = _match_by_tag(model_nodes, tag_value)
    elif selector.startswith("path:"):
        path_value = selector[5:].strip()
        matches = _match_by_path(model_nodes, path_value)
    else:
        # Exact model name match
        matches = _match_by_name(model_nodes, selector)

    # Handle match results
    if len(matches) == 0:
        raise NoMatchError(
            f"Selector '{selector}' matched no models. "
            f"Available models: {', '.join(sorted(n.get('name', node_id.split('.')[-1]) for node_id, n in list(model_nodes.items())[:10]))}"
            + (f"... ({len(model_nodes)} total)" if len(model_nodes) > 10 else "")
        )
    
    if len(matches) > 1:
        match_names = [model_nodes[m].get("name", m.split(".")[-1]) for m in matches]
        raise AmbiguousMatchError(
            f"Selector '{selector}' matched {len(matches)} models. "
            f"Please refine your selector to match exactly one model.\n"
            f"Matched models: {', '.join(sorted(match_names))}",
            matches=matches
        )

    # Single match - return node info
    node_id = matches[0]
    node = model_nodes[node_id]
    
    return {
        "node_id": node_id,
        "name": node.get("name"),
        "alias": node.get("alias") or node.get("name"),
        "database": node.get("database"),
        "schema": node.get("schema"),
        "relation_name": node.get("relation_name"),
        "resource_type": node.get("resource_type"),
    }


def _match_by_name(model_nodes: Dict[str, dict], name: str) -> List[str]:
    """Match models by exact name (case-insensitive)."""
    matches = []
    name_lower = name.lower()
    
    for node_id, node in model_nodes.items():
        node_name = node.get("name", "").lower()
        node_alias = (node.get("alias") or "").lower()
        
        if node_name == name_lower or node_alias == name_lower:
            matches.append(node_id)
    
    return matches


def _match_by_tag(model_nodes: Dict[str, dict], tag: str) -> List[str]:
    """Match models by tag (case-insensitive)."""
    matches = []
    tag_lower = tag.lower()
    
    for node_id, node in model_nodes.items():
        node_tags = [t.lower() for t in node.get("tags", [])]
        if tag_lower in node_tags:
            matches.append(node_id)
    
    return matches


def _match_by_path(model_nodes: Dict[str, dict], path: str) -> List[str]:
    """Match models by path prefix (case-insensitive, normalized)."""
    matches = []
    
    # Normalize path: replace backslashes, remove trailing slashes
    path_normalized = path.replace("\\", "/").rstrip("/").lower()
    
    for node_id, node in model_nodes.items():
        node_path = node.get("original_file_path", "") or node.get("path", "")
        node_path_normalized = node_path.replace("\\", "/").lower()
        
        # Match if path is prefix or contains the model file
        if node_path_normalized.startswith(path_normalized + "/") or node_path_normalized == path_normalized:
            matches.append(node_id)
    
    return matches


def list_available_models(manifest: dict, limit: int = 20) -> List[str]:
    """
    Return a list of available model names for error messages.
    
    Args:
        manifest: The dbt manifest dictionary
        limit: Maximum number of model names to return
        
    Returns:
        List of model names
    """
    model_names = []
    for node_id, node in manifest.get("nodes", {}).items():
        if node.get("resource_type") in ("model", "snapshot"):
            model_names.append(node.get("name", node_id.split(".")[-1]))
    
    return sorted(model_names)[:limit]
