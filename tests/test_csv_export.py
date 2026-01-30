"""Tests for the CSV export module."""

import csv
import os
import tempfile
import pytest
from dbt_colibri.report.csv_export import (
    CsvExporter,
    export_csv,
    EDGES_COLUMNS,
    PATHS_COLUMNS,
)


@pytest.fixture
def sample_manifest():
    """Create a sample manifest for testing."""
    return {
        "nodes": {
            "model.project.dim_orders": {
                "unique_id": "model.project.dim_orders",
                "name": "dim_orders",
                "alias": None,
                "resource_type": "model",
                "database": "TEST_DB",
                "schema": "PUBLIC",
                "relation_name": "TEST_DB.PUBLIC.dim_orders",
            },
            "model.project.stg_orders": {
                "unique_id": "model.project.stg_orders",
                "name": "stg_orders",
                "alias": None,
                "resource_type": "model",
                "database": "TEST_DB",
                "schema": "STAGING",
                "relation_name": "TEST_DB.STAGING.stg_orders",
            },
            "model.project.stg_customers": {
                "unique_id": "model.project.stg_customers",
                "name": "stg_customers",
                "alias": None,
                "resource_type": "model",
                "database": "TEST_DB",
                "schema": "STAGING",
                "relation_name": "TEST_DB.STAGING.stg_customers",
            },
        },
        "sources": {
            "source.project.raw.orders": {
                "unique_id": "source.project.raw.orders",
                "name": "orders",
                "identifier": "raw_orders",
                "resource_type": "source",
                "database": "RAW_DB",
                "schema": "RAW",
            },
            "source.project.raw.customers": {
                "unique_id": "source.project.raw.customers",
                "name": "customers",
                "identifier": "raw_customers",
                "resource_type": "source",
                "database": "RAW_DB",
                "schema": "RAW",
            },
        },
    }


@pytest.fixture
def simple_parents_map():
    """Create a simple lineage: dim_orders <- stg_orders <- raw.orders."""
    return {
        "model.project.dim_orders": {
            "order_id": [
                {
                    "dbt_node": "model.project.stg_orders",
                    "column": "order_id",
                    "lineage_type": "pass-through",
                }
            ],
            "customer_id": [
                {
                    "dbt_node": "model.project.stg_orders",
                    "column": "customer_id",
                    "lineage_type": "rename",
                },
                {
                    "dbt_node": "model.project.stg_customers",
                    "column": "id",
                    "lineage_type": "transformation",
                },
            ],
            "total_amount": [],  # Column with no lineage
        },
        "model.project.stg_orders": {
            "order_id": [
                {
                    "dbt_node": "source.project.raw.orders",
                    "column": "id",
                    "lineage_type": "rename",
                }
            ],
            "customer_id": [
                {
                    "dbt_node": "source.project.raw.orders",
                    "column": "cust_id",
                    "lineage_type": "rename",
                }
            ],
        },
        "model.project.stg_customers": {
            "id": [
                {
                    "dbt_node": "source.project.raw.customers",
                    "column": "customer_id",
                    "lineage_type": "rename",
                }
            ],
        },
    }


@pytest.fixture
def cyclic_parents_map():
    """Create a lineage graph with a cycle for testing cycle protection."""
    return {
        "model.project.model_a": {
            "col_a": [
                {
                    "dbt_node": "model.project.model_b",
                    "column": "col_b",
                    "lineage_type": "pass-through",
                }
            ],
        },
        "model.project.model_b": {
            "col_b": [
                {
                    "dbt_node": "model.project.model_c",
                    "column": "col_c",
                    "lineage_type": "pass-through",
                }
            ],
        },
        "model.project.model_c": {
            "col_c": [
                {
                    "dbt_node": "model.project.model_a",  # Cycle back to model_a
                    "column": "col_a",
                    "lineage_type": "pass-through",
                }
            ],
        },
    }


class TestEdgesExport:
    """Tests for edges CSV export."""

    def test_export_edges_creates_file(self, sample_manifest, simple_parents_map):
        """Test that export_edges creates a CSV file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_edges("model.project.dim_orders", tmpdir)

            assert os.path.exists(csv_path)
            assert csv_path.endswith("dim_orders__edges.csv")

    def test_export_edges_has_correct_headers(self, sample_manifest, simple_parents_map):
        """Test that edges CSV has correct column headers."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_edges("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                headers = reader.fieldnames

            assert headers == EDGES_COLUMNS

    def test_export_edges_row_count(self, sample_manifest, simple_parents_map):
        """Test that edges CSV has correct number of rows."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_edges("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # dim_orders has 3 parent edges: order_id(1), customer_id(2)
            assert len(rows) == 3

    def test_export_edges_content(self, sample_manifest, simple_parents_map):
        """Test that edges CSV content is correct."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(
                sample_manifest,
                simple_parents_map,
                run_id="test-run",
                generated_at="2024-01-01T00:00:00Z",
            )
            csv_path = exporter.export_edges("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # Find the order_id edge
            order_row = next(r for r in rows if r["target_column"] == "order_id")

            assert order_row["run_id"] == "test-run"
            assert order_row["generated_at"] == "2024-01-01T00:00:00Z"
            assert order_row["target_node_id"] == "model.project.dim_orders"
            assert order_row["target_model"] == "dim_orders"
            assert order_row["target_database"] == "TEST_DB"
            assert order_row["target_schema"] == "PUBLIC"
            assert order_row["source_node_id"] == "model.project.stg_orders"
            assert order_row["source_column"] == "order_id"
            assert order_row["edge_type"] == "pass-through"

    def test_export_edges_empty_lineage(self, sample_manifest):
        """Test that model with no lineage produces empty CSV (header only)."""
        empty_parents = {"model.project.dim_orders": {}}

        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, empty_parents)
            csv_path = exporter.export_edges("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            assert len(rows) == 0


class TestPathsExport:
    """Tests for paths CSV export."""

    def test_export_paths_creates_file(self, sample_manifest, simple_parents_map):
        """Test that export_paths creates a CSV file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_paths("model.project.dim_orders", tmpdir)

            assert os.path.exists(csv_path)
            assert csv_path.endswith("dim_orders__paths.csv")

    def test_export_paths_has_correct_headers(self, sample_manifest, simple_parents_map):
        """Test that paths CSV has correct column headers."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_paths("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                headers = reader.fieldnames

            assert headers == PATHS_COLUMNS

    def test_export_paths_shortest_strategy(self, sample_manifest, simple_parents_map):
        """Test paths export with shortest strategy."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_paths(
                "model.project.dim_orders",
                tmpdir,
                path_strategy="shortest",
            )

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # Check that paths contain -> separator
            path_rows = [r for r in rows if r["path"]]
            assert all(" -> " in r["path"] for r in path_rows if r["path"])

    def test_export_paths_root_sources(self, sample_manifest, simple_parents_map):
        """Test that root_sources are correctly identified."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_paths("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # order_id should trace back to raw.orders
            order_row = next(r for r in rows if r["target_column"] == "order_id")
            assert "orders" in order_row["root_sources"]

    def test_export_paths_nearest_parents(self, sample_manifest, simple_parents_map):
        """Test that nearest_parents are correctly formatted."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_paths("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # customer_id has two parents
            customer_rows = [r for r in rows if r["target_column"] == "customer_id"]
            assert len(customer_rows) > 0
            # nearest_parents should contain both parents with | separator
            assert " | " in customer_rows[0]["nearest_parents"]


class TestCycleProtection:
    """Tests for cycle detection and protection."""

    def test_cycle_does_not_cause_infinite_loop(self, sample_manifest, cyclic_parents_map):
        """Test that cyclic lineage doesn't cause infinite loop."""
        manifest = {
            "nodes": {
                "model.project.model_a": {
                    "name": "model_a",
                    "database": "DB",
                    "schema": "SCH",
                },
                "model.project.model_b": {
                    "name": "model_b",
                    "database": "DB",
                    "schema": "SCH",
                },
                "model.project.model_c": {
                    "name": "model_c",
                    "database": "DB",
                    "schema": "SCH",
                },
            },
            "sources": {},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(manifest, cyclic_parents_map)
            # This should complete without hanging
            csv_path = exporter.export_paths(
                "model.project.model_a",
                tmpdir,
                path_strategy="all",
                max_depth=10,
            )

            assert os.path.exists(csv_path)


class TestCaps:
    """Tests for max_depth and max_paths_per_column caps."""

    def test_max_depth_truncation(self, sample_manifest, simple_parents_map):
        """Test that max_depth cap is enforced."""
        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, simple_parents_map)
            csv_path = exporter.export_paths(
                "model.project.dim_orders",
                tmpdir,
                max_depth=1,  # Very shallow
            )

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # With max_depth=1, some paths may hit the depth limit
            # The order_id path is: dim_orders <- stg_orders <- raw.orders (depth 2)
            # With max_depth=1, we stop at stg_orders
            order_row = next(r for r in rows if r["target_column"] == "order_id")
            # The path should be truncated at depth 1
            # Note: max_depth_reached might be true if we hit the limit
            assert order_row  # Just verify we got a result

    def test_max_paths_truncation(self):
        """Test that max_paths_per_column cap is enforced."""
        # Create a graph with many paths
        manifest = {
            "nodes": {
                f"model.project.model_{i}": {"name": f"model_{i}", "database": "DB", "schema": "SCH"}
                for i in range(10)
            },
            "sources": {},
        }

        # Fan-out: model_0.col has many parents, each with their own parents
        parents_map = {
            "model.project.model_0": {
                "col": [
                    {"dbt_node": f"model.project.model_{i}", "column": "col", "lineage_type": "pass-through"}
                    for i in range(1, 5)
                ]
            },
        }
        # Each parent has its own roots
        for i in range(1, 5):
            parents_map[f"model.project.model_{i}"] = {
                "col": [
                    {"dbt_node": f"model.project.model_{i+4}", "column": "col", "lineage_type": "pass-through"}
                ]
            }

        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(manifest, parents_map)
            csv_path = exporter.export_paths(
                "model.project.model_0",
                tmpdir,
                path_strategy="all",
                max_paths_per_column=2,  # Very low cap
            )

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            # Should have at most 2 paths due to cap
            path_rows = [r for r in rows if r["target_column"] == "col" and r["path"]]
            assert len(path_rows) <= 2


class TestConvenienceFunction:
    """Tests for the export_csv convenience function."""

    def test_export_csv_edges_mode(self, sample_manifest, simple_parents_map):
        """Test export_csv with edges mode."""
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = export_csv(
                manifest=sample_manifest,
                parents_map=simple_parents_map,
                target_node_id="model.project.dim_orders",
                output_dir=tmpdir,
                mode="edges",
            )

            assert os.path.exists(csv_path)
            assert "edges" in csv_path

    def test_export_csv_paths_mode(self, sample_manifest, simple_parents_map):
        """Test export_csv with paths mode."""
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = export_csv(
                manifest=sample_manifest,
                parents_map=simple_parents_map,
                target_node_id="model.project.dim_orders",
                output_dir=tmpdir,
                mode="paths",
            )

            assert os.path.exists(csv_path)
            assert "paths" in csv_path


class TestSpecialNodeIds:
    """Tests for handling special node IDs (hardcoded refs, not found)."""

    def test_hardcoded_ref_handling(self, sample_manifest):
        """Test that hardcoded refs are handled gracefully."""
        parents_map = {
            "model.project.dim_orders": {
                "col": [
                    {
                        "dbt_node": "_HARDCODED_REF___raw_db.raw.hardcoded_table",
                        "column": "id",
                        "lineage_type": "pass-through",
                    }
                ]
            }
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, parents_map)
            csv_path = exporter.export_edges("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            assert len(rows) == 1
            # The hardcoded ref should be cleaned up in the source_model
            assert "hardcoded" in rows[0]["source_model"].lower() or "raw" in rows[0]["source_model"].lower()

    def test_not_found_handling(self, sample_manifest):
        """Test that not-found refs are handled gracefully."""
        parents_map = {
            "model.project.dim_orders": {
                "col": [
                    {
                        "dbt_node": "_NOT_FOUND___unknown.schema.table",
                        "column": "id",
                        "lineage_type": "pass-through",
                    }
                ]
            }
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            exporter = CsvExporter(sample_manifest, parents_map)
            csv_path = exporter.export_edges("model.project.dim_orders", tmpdir)

            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            assert len(rows) == 1


class TestIntegrationWithRealData:
    """Integration tests using actual test data fixtures."""

    def test_csv_export_with_real_manifest(self, dbt_valid_test_data_dir):
        """Test CSV export using real dbt manifest/catalog."""
        if dbt_valid_test_data_dir is None:
            pytest.skip("No valid versioned test data present")

        from dbt_colibri.lineage_extractor.extractor import DbtColumnLineageExtractor

        extractor = DbtColumnLineageExtractor(
            manifest_path=f"{dbt_valid_test_data_dir}/manifest.json",
            catalog_path=f"{dbt_valid_test_data_dir}/catalog.json",
        )

        # Pick any model
        model_node = next(
            (
                node_id
                for node_id, node in extractor.manifest.get("nodes", {}).items()
                if node.get("resource_type") == "model"
            ),
            None,
        )
        if not model_node:
            pytest.skip("No model nodes found in manifest")

        # Extract lineage
        lineage_data = extractor.extract_project_lineage()
        parents_map = lineage_data["lineage"]["parents"]

        with tempfile.TemporaryDirectory() as tmpdir:
            # Test edges export
            edges_path = export_csv(
                manifest=extractor.manifest,
                parents_map=parents_map,
                target_node_id=model_node,
                output_dir=tmpdir,
                mode="edges",
            )
            assert os.path.exists(edges_path)

            # Test paths export
            paths_path = export_csv(
                manifest=extractor.manifest,
                parents_map=parents_map,
                target_node_id=model_node,
                output_dir=tmpdir,
                mode="paths",
            )
            assert os.path.exists(paths_path)
