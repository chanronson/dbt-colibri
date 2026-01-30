# src/dbt_colibri/cli/cli.py

import click
import os
import sys
from ..lineage_extractor.extractor import DbtColumnLineageExtractor
from ..report.generator import DbtColibriReportGenerator
from importlib.metadata import version, PackageNotFoundError

COLIBRI_LOGO = r"""
 ______     ______     __         __     ______     ______     __    
/\  ___\   /\  __ \   /\ \       /\ \   /\  == \   /\  == \   /\ \   
\ \ \____  \ \ \/\ \  \ \ \____  \ \ \  \ \  __<   \ \  __<   \ \ \  
 \ \_____\  \ \_____\  \ \_____\  \ \_\  \ \_____\  \ \_\ \_\  \ \_\ 
  \/_____/   \/_____/   \/_____/   \/_/   \/_____/   \/_/ /_/   \/_/ 
"""

try:
    __version__ = version("dbt-colibri")
except PackageNotFoundError:
    __version__ = "unknown"

@click.group()
@click.version_option(__version__, prog_name="dbt-colibri")
def cli():
    click.echo(f"{COLIBRI_LOGO}\n")
    click.echo("Welcome to dbt-colibri 🐦")
    """dbt-colibri CLI tool"""
    pass

@cli.command("generate")
@click.option(
    "--output-dir",
    type=str,
    default="dist",
    help="Directory to save both JSON and HTML files (default: dist)"
)
@click.option(
    "--manifest",
    type=str,
    default="target/manifest.json",
    help="Path to dbt manifest.json file (default: target/manifest.json)"
)
@click.option(
    "--catalog", 
    type=str,
    default="target/catalog.json",
    help="Path to dbt catalog.json file (default: target/catalog.json)"
)
@click.option(
    "--debug",
    is_flag=True,
    default=False,
    help="Enable debug-level logging"
)
@click.option(
    "--light",
    is_flag=True,
    default=False,
    help="Enable light mode (excludes compiled_code from output for smaller file size)"
)
@click.option(
    "--csv",
    is_flag=True,
    default=False,
    help="Enable CSV export for the selected model (requires --select)"
)
@click.option(
    "--csv-out",
    type=str,
    default="dist/colibri_csv",
    help="Output directory for CSV files (default: dist/colibri_csv)"
)
@click.option(
    "--select",
    type=str,
    default=None,
    help="dbt-style selector resolving to exactly one model (e.g., dim_orders, tag:finance, path:models/marts)"
)
@click.option(
    "--csv-mode",
    type=click.Choice(["edges", "paths"], case_sensitive=False),
    default="edges",
    help="CSV export mode: edges (direct parents) or paths (full lineage paths)"
)
@click.option(
    "--path-strategy",
    type=click.Choice(["shortest", "all"], case_sensitive=False),
    default="shortest",
    help="Path enumeration strategy for --csv-mode=paths"
)
@click.option(
    "--max-depth",
    type=int,
    default=25,
    help="Maximum upstream hops for path expansion (default: 25)"
)
@click.option(
    "--max-paths-per-column",
    type=int,
    default=50,
    help="Maximum number of lineage paths per target column (default: 50)"
)
@click.option(
    "--run-id",
    type=str,
    default=None,
    help="Optional identifier stored in CSV rows"
)
def generate_report(output_dir, manifest, catalog, debug, light, csv, csv_out, select, csv_mode, path_strategy, max_depth, max_paths_per_column, run_id):
    """Generate a dbt-colibri lineage report with both JSON and HTML output."""
    import logging
    from ..utils import log
    from ..utils.selector import resolve_single_model, SelectorError
    from ..report.csv_export import export_csv

    try:
        # Set up logging based on flag
        log_level = logging.DEBUG if debug else logging.INFO
        logger = log.setup_logging(level=log_level)

        # Validate CSV-related options
        if csv and not select:
            logger.error("❌ --csv requires --select to specify a model")
            sys.exit(1)
        
        if csv_mode == "paths":
            if max_depth <= 0:
                logger.error("❌ --max-depth must be > 0")
                sys.exit(1)
            if max_paths_per_column <= 0:
                logger.error("❌ --max-paths-per-column must be > 0")
                sys.exit(1)

        if not os.path.exists(manifest):
            logger.error(f"❌ Manifest file not found at {manifest}")
            sys.exit(1)
        if not os.path.exists(catalog):
            logger.error(f"❌ Catalog file not found at {catalog}")
            sys.exit(1)

        logger.info("Loading dbt manifest and catalog...")
        extractor = DbtColumnLineageExtractor(manifest, catalog)

        # --- Log version info (matches what will end up in metadata) ---
        manifest_meta = extractor.manifest.get("metadata", {})
        adapter = manifest_meta.get("adapter_type", "unknown")
        dbt_version = manifest_meta.get("dbt_version", "unknown")
        project = manifest_meta.get("project_name", "unknown")

        logger.info(
            "Running with configuration:\n"
            f"         dbt-colbri version : {extractor.colibri_version}\n"
            f"         dbt version        : {dbt_version}\n"
            f"         SQL dialect        : {adapter}\n"
            f"         dbt project        : {project}"
        )

        # --- CSV Export Mode ---
        if csv:
            # Resolve the selector to a single model
            try:
                selected_model = resolve_single_model(extractor.manifest, select)
                target_node_id = selected_model["node_id"]
                logger.info(f"Selected model: {selected_model['name']} ({target_node_id})")
            except SelectorError as e:
                logger.error(f"❌ Selector error: {str(e)}")
                sys.exit(1)

            logger.info("Extracting lineage data...")
            lineage_data = extractor.extract_project_lineage()
            parents_map = lineage_data["lineage"]["parents"]

            logger.info(f"Exporting CSV ({csv_mode} mode)...")
            csv_path = export_csv(
                manifest=extractor.manifest,
                parents_map=parents_map,
                target_node_id=target_node_id,
                output_dir=csv_out,
                mode=csv_mode,
                path_strategy=path_strategy,
                max_depth=max_depth,
                max_paths_per_column=max_paths_per_column,
                run_id=run_id,
            )

            click.echo("\n")
            click.echo("✅ CSV export completed!")
            click.echo(f"  📊 CSV: {csv_path}")
            sys.exit(0)

        # --- Standard HTML/JSON Report Mode ---
        logger.info("Extracting lineage data...")
        report_generator = DbtColibriReportGenerator(extractor, light_mode=light)

        logger.info("Generating report...")
        report_generator.generate_report(output_dir=output_dir)
        click.echo("\n")
        click.echo("✅ Report completed!")
        click.echo(f"  📁 JSON: {output_dir}/colibri-manifest.json")
        click.echo(f"  🌐 HTML: {output_dir}/index.html")
        sys.exit(0)
    except Exception as e:
        logger.error(f"❌ Error: {str(e)}")
        sys.exit(1)


if __name__ == "__main__":
    cli()
