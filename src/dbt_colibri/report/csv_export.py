# src/dbt_colibri/report/csv_export.py
"""
CSV export for column-level lineage.

Supports two modes:
- edges: Direct parent edges for a selected model
- paths: Full lineage paths with roots and cycle protection
"""

import csv
import logging
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger("colibri")


# CSV column headers
EDGES_COLUMNS = [
    "run_id",
    "generated_at",
    "target_node_id",
    "target_model",
    "target_database",
    "target_schema",
    "target_table",
    "target_column",
    "source_node_id",
    "source_model",
    "source_database",
    "source_schema",
    "source_table",
    "source_column",
    "edge_type",
]

PATHS_COLUMNS = [
    "run_id",
    "generated_at",
    "target_node_id",
    "target_model",
    "target_database",
    "target_schema",
    "target_table",
    "target_column",
    "path_index",
    "path",
    "nearest_parents",
    "root_sources",
    "max_depth_reached",
    "path_truncated",
]


class CsvExporter:
    """Export column-level lineage to CSV format."""

    def __init__(
        self,
        manifest: dict,
        parents_map: dict,
        run_id: Optional[str] = None,
        generated_at: Optional[str] = None,
    ):
        """
        Initialize the CSV exporter.

        Args:
            manifest: The dbt manifest dictionary
            parents_map: The parents lineage map from extract_project_lineage()
                         Structure: {model_node_id: {column: [{"dbt_node": ..., "column": ..., "lineage_type": ...}]}}
            run_id: Optional run identifier for CSV rows
            generated_at: ISO timestamp, defaults to current UTC time
        """
        self.manifest = manifest
        self.parents_map = parents_map
        self.run_id = run_id or ""
        self.generated_at = generated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        
        # Cache for node metadata
        self._node_cache: Dict[str, dict] = {}

    def _get_node_metadata(self, node_id: str) -> dict:
        """Get metadata for a node, with caching."""
        if node_id in self._node_cache:
            return self._node_cache[node_id]

        # Try to find in manifest nodes or sources
        node = (
            self.manifest.get("nodes", {}).get(node_id)
            or self.manifest.get("sources", {}).get(node_id)
        )

        if node:
            metadata = {
                "name": node.get("name", node_id.split(".")[-1]),
                "database": node.get("database", ""),
                "schema": node.get("schema", ""),
                "table": node.get("alias") or node.get("identifier") or node.get("name", ""),
            }
        else:
            # Handle special node IDs (hardcoded refs, not found)
            name = node_id.split(".")[-1] if "." in node_id else node_id
            if node_id.startswith("_HARDCODED_REF___"):
                name = node_id.replace("_HARDCODED_REF___", "")
            elif node_id.startswith("_NOT_FOUND___"):
                name = node_id.replace("_NOT_FOUND___", "")
            
            metadata = {
                "name": name,
                "database": "",
                "schema": "",
                "table": name,
            }

        self._node_cache[node_id] = metadata
        return metadata

    def export_edges(
        self,
        target_node_id: str,
        output_dir: str,
    ) -> str:
        """
        Export direct lineage edges for a selected model to CSV.

        Args:
            target_node_id: The dbt unique_id of the target model
            output_dir: Directory to write the CSV file

        Returns:
            Path to the written CSV file
        """
        # Get target model metadata
        target_meta = self._get_node_metadata(target_node_id)
        target_name = target_meta["name"]

        # Get column lineage for the target model
        model_lineage = self.parents_map.get(target_node_id, {})

        # Build rows
        rows: List[dict] = []
        for target_column, parents in model_lineage.items():
            for parent in parents:
                source_node_id = parent.get("dbt_node", "")
                source_column = parent.get("column", "")
                edge_type = parent.get("lineage_type", "")

                source_meta = self._get_node_metadata(source_node_id)

                rows.append({
                    "run_id": self.run_id,
                    "generated_at": self.generated_at,
                    "target_node_id": target_node_id,
                    "target_model": target_meta["name"],
                    "target_database": target_meta["database"],
                    "target_schema": target_meta["schema"],
                    "target_table": target_meta["table"],
                    "target_column": target_column,
                    "source_node_id": source_node_id,
                    "source_model": source_meta["name"],
                    "source_database": source_meta["database"],
                    "source_schema": source_meta["schema"],
                    "source_table": source_meta["table"],
                    "source_column": source_column,
                    "edge_type": edge_type,
                })

        # Sort rows for deterministic output
        rows.sort(key=lambda r: (r["target_column"], r["source_node_id"], r["source_column"]))

        # Write CSV
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        
        csv_path = output_path / f"{target_name}__edges.csv"
        
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=EDGES_COLUMNS, quoting=csv.QUOTE_MINIMAL)
            writer.writeheader()
            writer.writerows(rows)

        logger.info(f"Wrote {len(rows)} edges to {csv_path}")
        return str(csv_path)

    def export_paths(
        self,
        target_node_id: str,
        output_dir: str,
        path_strategy: str = "shortest",
        max_depth: int = 25,
        max_paths_per_column: int = 50,
    ) -> str:
        """
        Export lineage paths for a selected model to CSV.

        Args:
            target_node_id: The dbt unique_id of the target model
            output_dir: Directory to write the CSV file
            path_strategy: "shortest" (BFS to first root) or "all" (enumerate all paths)
            max_depth: Maximum upstream hops
            max_paths_per_column: Maximum paths per column (safety cap)

        Returns:
            Path to the written CSV file
        """
        target_meta = self._get_node_metadata(target_node_id)
        target_name = target_meta["name"]

        # Get column lineage for the target model
        model_lineage = self.parents_map.get(target_node_id, {})

        rows: List[dict] = []
        
        for target_column in sorted(model_lineage.keys()):
            parents = model_lineage[target_column]
            
            # Compute nearest parents (direct)
            nearest_parents = self._format_parent_list(parents)
            
            # Compute paths
            if path_strategy == "shortest":
                paths_result = self._compute_shortest_paths(
                    target_node_id, target_column, max_depth
                )
            else:
                paths_result = self._compute_all_paths(
                    target_node_id, target_column, max_depth, max_paths_per_column
                )

            paths = paths_result["paths"]
            roots = paths_result["roots"]
            max_depth_reached = paths_result["max_depth_reached"]
            truncated = paths_result["truncated"]

            # Format root sources
            root_sources = " | ".join(sorted(roots))

            # If no paths (column has no parents), emit one row with empty path
            if not paths:
                rows.append({
                    "run_id": self.run_id,
                    "generated_at": self.generated_at,
                    "target_node_id": target_node_id,
                    "target_model": target_meta["name"],
                    "target_database": target_meta["database"],
                    "target_schema": target_meta["schema"],
                    "target_table": target_meta["table"],
                    "target_column": target_column,
                    "path_index": 0,
                    "path": "",
                    "nearest_parents": nearest_parents,
                    "root_sources": root_sources,
                    "max_depth_reached": str(max_depth_reached).lower(),
                    "path_truncated": str(truncated).lower(),
                })
            else:
                for idx, path_str in enumerate(paths):
                    rows.append({
                        "run_id": self.run_id,
                        "generated_at": self.generated_at,
                        "target_node_id": target_node_id,
                        "target_model": target_meta["name"],
                        "target_database": target_meta["database"],
                        "target_schema": target_meta["schema"],
                        "target_table": target_meta["table"],
                        "target_column": target_column,
                        "path_index": idx,
                        "path": path_str,
                        "nearest_parents": nearest_parents,
                        "root_sources": root_sources,
                        "max_depth_reached": str(max_depth_reached).lower(),
                        "path_truncated": str(truncated).lower(),
                    })

        # Write CSV
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        
        csv_path = output_path / f"{target_name}__paths.csv"
        
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=PATHS_COLUMNS, quoting=csv.QUOTE_MINIMAL)
            writer.writeheader()
            writer.writerows(rows)

        logger.info(f"Wrote {len(rows)} path rows to {csv_path}")
        return str(csv_path)

    def _format_parent_list(self, parents: List[dict]) -> str:
        """Format a list of parent references as a delimited string."""
        formatted = []
        for p in parents:
            node_id = p.get("dbt_node", "")
            col = p.get("column", "")
            meta = self._get_node_metadata(node_id)
            formatted.append(f"{meta['name']}.{col}")
        return " | ".join(sorted(formatted))

    def _format_path_segment(self, node_id: str, column: str) -> str:
        """Format a single path segment as model.column."""
        meta = self._get_node_metadata(node_id)
        return f"{meta['name']}.{column}"

    def _compute_shortest_paths(
        self,
        start_node: str,
        start_column: str,
        max_depth: int,
    ) -> dict:
        """
        Compute shortest paths to root sources using BFS.
        Returns one path per unique root.
        """
        paths: List[str] = []
        roots: Set[str] = set()
        max_depth_reached = False

        # BFS: queue of (node_id, column, path_so_far, depth)
        queue: deque = deque()
        visited: Set[Tuple[str, str]] = set()
        
        # Initialize with direct parents
        direct_parents = self.parents_map.get(start_node, {}).get(start_column, [])
        
        if not direct_parents:
            # No parents = this is a root or has no lineage
            return {"paths": [], "roots": set(), "max_depth_reached": False, "truncated": False}

        for parent in direct_parents:
            parent_node = parent.get("dbt_node", "")
            parent_col = parent.get("column", "")
            path_segment = self._format_path_segment(parent_node, parent_col)
            queue.append((parent_node, parent_col, [path_segment], 1))

        roots_found: Dict[str, str] = {}  # root_key -> path_string

        while queue:
            node_id, column, path_so_far, depth = queue.popleft()

            # Cycle detection
            key = (node_id, column)
            if key in visited:
                continue
            visited.add(key)

            # Check depth limit
            if depth > max_depth:
                max_depth_reached = True
                continue

            # Get parents of this node/column
            node_parents = self.parents_map.get(node_id, {}).get(column, [])

            if not node_parents:
                # This is a root
                root_key = f"{node_id}.{column}"
                if root_key not in roots_found:
                    path_str = " -> ".join(reversed(path_so_far))
                    roots_found[root_key] = path_str
                    roots.add(self._format_path_segment(node_id, column))
            else:
                # Continue traversal
                for parent in node_parents:
                    parent_node = parent.get("dbt_node", "")
                    parent_col = parent.get("column", "")
                    parent_key = (parent_node, parent_col)
                    
                    if parent_key not in visited:
                        new_path = path_so_far + [self._format_path_segment(parent_node, parent_col)]
                        queue.append((parent_node, parent_col, new_path, depth + 1))

        paths = list(roots_found.values())
        return {
            "paths": paths,
            "roots": roots,
            "max_depth_reached": max_depth_reached,
            "truncated": False,
        }

    def _compute_all_paths(
        self,
        start_node: str,
        start_column: str,
        max_depth: int,
        max_paths: int,
    ) -> dict:
        """
        Compute all paths to root sources using DFS with caps.
        """
        paths: List[str] = []
        roots: Set[str] = set()
        max_depth_reached = False
        truncated = False

        # DFS with explicit stack: (node_id, column, path_so_far, visited_set, depth)
        stack: List[Tuple[str, str, List[str], Set[Tuple[str, str]], int]] = []
        
        # Initialize with direct parents
        direct_parents = self.parents_map.get(start_node, {}).get(start_column, [])
        
        if not direct_parents:
            return {"paths": [], "roots": set(), "max_depth_reached": False, "truncated": False}

        for parent in direct_parents:
            parent_node = parent.get("dbt_node", "")
            parent_col = parent.get("column", "")
            path_segment = self._format_path_segment(parent_node, parent_col)
            initial_visited = {(start_node, start_column)}
            stack.append((parent_node, parent_col, [path_segment], initial_visited, 1))

        while stack:
            if len(paths) >= max_paths:
                truncated = True
                break

            node_id, column, path_so_far, visited, depth = stack.pop()

            # Cycle detection (per-path)
            key = (node_id, column)
            if key in visited:
                continue
            
            new_visited = visited | {key}

            # Check depth limit
            if depth > max_depth:
                max_depth_reached = True
                continue

            # Get parents of this node/column
            node_parents = self.parents_map.get(node_id, {}).get(column, [])

            if not node_parents:
                # This is a root - record the path
                path_str = " -> ".join(reversed(path_so_far))
                paths.append(path_str)
                roots.add(self._format_path_segment(node_id, column))
            else:
                # Continue traversal
                for parent in node_parents:
                    parent_node = parent.get("dbt_node", "")
                    parent_col = parent.get("column", "")
                    parent_key = (parent_node, parent_col)
                    
                    if parent_key not in new_visited:
                        new_path = path_so_far + [self._format_path_segment(parent_node, parent_col)]
                        stack.append((parent_node, parent_col, new_path, new_visited, depth + 1))

        return {
            "paths": paths,
            "roots": roots,
            "max_depth_reached": max_depth_reached,
            "truncated": truncated,
        }


def export_csv(
    manifest: dict,
    parents_map: dict,
    target_node_id: str,
    output_dir: str,
    mode: str = "edges",
    path_strategy: str = "shortest",
    max_depth: int = 25,
    max_paths_per_column: int = 50,
    run_id: Optional[str] = None,
) -> str:
    """
    Convenience function to export CSV for a target model.

    Args:
        manifest: The dbt manifest dictionary
        parents_map: The parents lineage map
        target_node_id: The dbt unique_id of the target model
        output_dir: Directory to write the CSV file
        mode: "edges" or "paths"
        path_strategy: "shortest" or "all" (for paths mode)
        max_depth: Maximum upstream hops (for paths mode)
        max_paths_per_column: Maximum paths per column (for paths mode)
        run_id: Optional run identifier

    Returns:
        Path to the written CSV file
    """
    exporter = CsvExporter(
        manifest=manifest,
        parents_map=parents_map,
        run_id=run_id,
    )

    if mode == "edges":
        return exporter.export_edges(target_node_id, output_dir)
    else:
        return exporter.export_paths(
            target_node_id,
            output_dir,
            path_strategy=path_strategy,
            max_depth=max_depth,
            max_paths_per_column=max_paths_per_column,
        )
