"""Tests for the selector module."""

import pytest
from dbt_colibri.utils.selector import (
    resolve_single_model,
    NoMatchError,
    AmbiguousMatchError,
    list_available_models,
)


@pytest.fixture
def sample_manifest():
    """Create a sample manifest for testing selector resolution."""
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
                "tags": ["finance", "core"],
                "original_file_path": "models/marts/dim_orders.sql",
                "path": "marts/dim_orders.sql",
            },
            "model.project.dim_customers": {
                "unique_id": "model.project.dim_customers",
                "name": "dim_customers",
                "alias": None,
                "resource_type": "model",
                "database": "TEST_DB",
                "schema": "PUBLIC",
                "relation_name": "TEST_DB.PUBLIC.dim_customers",
                "tags": ["finance"],
                "original_file_path": "models/marts/dim_customers.sql",
                "path": "marts/dim_customers.sql",
            },
            "model.project.stg_orders": {
                "unique_id": "model.project.stg_orders",
                "name": "stg_orders",
                "alias": "stg_orders_alias",
                "resource_type": "model",
                "database": "TEST_DB",
                "schema": "STAGING",
                "relation_name": "TEST_DB.STAGING.stg_orders_alias",
                "tags": [],
                "original_file_path": "models/staging/stg_orders.sql",
                "path": "staging/stg_orders.sql",
            },
            "snapshot.project.orders_snapshot": {
                "unique_id": "snapshot.project.orders_snapshot",
                "name": "orders_snapshot",
                "alias": None,
                "resource_type": "snapshot",
                "database": "TEST_DB",
                "schema": "SNAPSHOTS",
                "relation_name": "TEST_DB.SNAPSHOTS.orders_snapshot",
                "tags": [],
                "original_file_path": "snapshots/orders_snapshot.sql",
                "path": "snapshots/orders_snapshot.sql",
            },
            "test.project.not_null_orders_id": {
                "unique_id": "test.project.not_null_orders_id",
                "name": "not_null_orders_id",
                "resource_type": "test",
                "database": "TEST_DB",
                "schema": "PUBLIC",
            },
        },
        "sources": {
            "source.project.raw.orders": {
                "unique_id": "source.project.raw.orders",
                "name": "orders",
                "resource_type": "source",
                "database": "RAW_DB",
                "schema": "RAW",
            },
        },
    }


class TestResolveByName:
    """Tests for exact name matching."""

    def test_exact_name_match(self, sample_manifest):
        """Test matching by exact model name."""
        result = resolve_single_model(sample_manifest, "dim_orders")
        
        assert result["node_id"] == "model.project.dim_orders"
        assert result["name"] == "dim_orders"
        assert result["database"] == "TEST_DB"
        assert result["schema"] == "PUBLIC"

    def test_case_insensitive_match(self, sample_manifest):
        """Test that name matching is case-insensitive."""
        result = resolve_single_model(sample_manifest, "DIM_ORDERS")
        
        assert result["node_id"] == "model.project.dim_orders"
        assert result["name"] == "dim_orders"

    def test_match_by_alias(self, sample_manifest):
        """Test matching by model alias."""
        result = resolve_single_model(sample_manifest, "stg_orders_alias")
        
        assert result["node_id"] == "model.project.stg_orders"
        assert result["alias"] == "stg_orders_alias"

    def test_match_snapshot(self, sample_manifest):
        """Test matching a snapshot node."""
        result = resolve_single_model(sample_manifest, "orders_snapshot")
        
        assert result["node_id"] == "snapshot.project.orders_snapshot"
        assert result["resource_type"] == "snapshot"

    def test_no_match_raises_error(self, sample_manifest):
        """Test that non-existent model raises NoMatchError."""
        with pytest.raises(NoMatchError) as exc_info:
            resolve_single_model(sample_manifest, "nonexistent_model")
        
        assert "matched no models" in str(exc_info.value)

    def test_empty_selector_raises_error(self, sample_manifest):
        """Test that empty selector raises NoMatchError."""
        with pytest.raises(NoMatchError):
            resolve_single_model(sample_manifest, "")

        with pytest.raises(NoMatchError):
            resolve_single_model(sample_manifest, "   ")


class TestResolveByTag:
    """Tests for tag-based matching."""

    def test_unique_tag_match(self, sample_manifest):
        """Test matching by tag that resolves to one model."""
        result = resolve_single_model(sample_manifest, "tag:core")
        
        assert result["node_id"] == "model.project.dim_orders"

    def test_ambiguous_tag_raises_error(self, sample_manifest):
        """Test that tag matching multiple models raises AmbiguousMatchError."""
        with pytest.raises(AmbiguousMatchError) as exc_info:
            resolve_single_model(sample_manifest, "tag:finance")
        
        error = exc_info.value
        assert len(error.matches) == 2
        assert "matched 2 models" in str(error)

    def test_tag_case_insensitive(self, sample_manifest):
        """Test that tag matching is case-insensitive."""
        result = resolve_single_model(sample_manifest, "tag:CORE")
        
        assert result["node_id"] == "model.project.dim_orders"

    def test_nonexistent_tag(self, sample_manifest):
        """Test that non-existent tag raises NoMatchError."""
        with pytest.raises(NoMatchError):
            resolve_single_model(sample_manifest, "tag:nonexistent")


class TestResolveByPath:
    """Tests for path-based matching."""

    def test_path_prefix_match(self, sample_manifest):
        """Test matching by path prefix."""
        # This should match only stg_orders since it's the only model in staging/
        result = resolve_single_model(sample_manifest, "path:models/staging")
        
        assert result["node_id"] == "model.project.stg_orders"

    def test_ambiguous_path_raises_error(self, sample_manifest):
        """Test that path matching multiple models raises AmbiguousMatchError."""
        with pytest.raises(AmbiguousMatchError) as exc_info:
            resolve_single_model(sample_manifest, "path:models/marts")
        
        error = exc_info.value
        assert len(error.matches) == 2  # dim_orders and dim_customers

    def test_path_normalized(self, sample_manifest):
        """Test that paths are normalized (backslashes, trailing slashes)."""
        result = resolve_single_model(sample_manifest, "path:models\\staging\\")
        
        assert result["node_id"] == "model.project.stg_orders"

    def test_nonexistent_path(self, sample_manifest):
        """Test that non-existent path raises NoMatchError."""
        with pytest.raises(NoMatchError):
            resolve_single_model(sample_manifest, "path:models/nonexistent")


class TestListAvailableModels:
    """Tests for list_available_models helper."""

    def test_lists_models_and_snapshots(self, sample_manifest):
        """Test that both models and snapshots are listed."""
        models = list_available_models(sample_manifest)
        
        assert "dim_orders" in models
        assert "dim_customers" in models
        assert "stg_orders" in models
        assert "orders_snapshot" in models
        # Tests and sources should not be listed
        assert "not_null_orders_id" not in models
        assert "orders" not in models

    def test_respects_limit(self, sample_manifest):
        """Test that limit parameter works."""
        models = list_available_models(sample_manifest, limit=2)
        
        assert len(models) == 2

    def test_sorted_output(self, sample_manifest):
        """Test that output is sorted alphabetically."""
        models = list_available_models(sample_manifest)
        
        assert models == sorted(models)


class TestEdgeCases:
    """Tests for edge cases and error handling."""

    def test_empty_manifest(self):
        """Test handling of empty manifest."""
        with pytest.raises(NoMatchError):
            resolve_single_model({}, "any_model")

    def test_manifest_without_nodes(self):
        """Test handling of manifest without nodes key."""
        with pytest.raises(NoMatchError):
            resolve_single_model({"sources": {}}, "any_model")

    def test_whitespace_handling(self, sample_manifest):
        """Test that whitespace in selector is trimmed."""
        result = resolve_single_model(sample_manifest, "  dim_orders  ")
        
        assert result["node_id"] == "model.project.dim_orders"

    def test_tag_with_whitespace(self, sample_manifest):
        """Test that whitespace after tag: prefix is trimmed."""
        result = resolve_single_model(sample_manifest, "tag:  core  ")
        
        assert result["node_id"] == "model.project.dim_orders"
