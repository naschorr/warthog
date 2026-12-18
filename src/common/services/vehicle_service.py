import logging

logger = logging.getLogger(__name__)

import json
import re
from pathlib import Path
from typing import Optional
from datetime import datetime

from src.common.configuration import VehicleServiceConfig
from src.common.enums import Country, VehicleType
from src.common.models.vehicle_models import Vehicle
from src.common.services.versioned_data_file_index import VersionedDataFileIndex


class VehicleService:
    """
    Handles operations related to War Thunder vehicle data.
    """

    # Statics

    VEHICLE_NAME_COUNTRY_REGEX = re.compile(r"^(.+?)\s*\(([^)\d]+)\)$")

    ## Lifecycle

    def __init__(self, config: VehicleServiceConfig):
        self._config = config

        self._vehicle_data_directory_path = self._config.processed_vehicle_data_directory_path
        self._game_version_to_release_datetime_path = self._config.game_version_to_release_datetime_file_path
        self._vehicle_data_index = VersionedDataFileIndex(
            self._vehicle_data_directory_path,
            self._game_version_to_release_datetime_path,
            "processed_vehicle_data",
        )

        self._vehicle_data_paths = self._vehicle_data_index.paths_by_datetime
        self._vehicle_data_datetimes = sorted(self._vehicle_data_paths, reverse=True)
        self._vehicle_data: dict[datetime, dict[str, Vehicle]] = {}

    ## Methods

    def _index_vehicle_data_files(
        self, vehicle_data_directory_path: Path, game_version_to_release_datetime_path: Path
    ) -> dict[datetime, Path]:
        """
        Index processed vehicle JSON files by their release datetime without loading their contents.
        """
        return VersionedDataFileIndex(
            vehicle_data_directory_path,
            game_version_to_release_datetime_path,
            "processed_vehicle_data",
        ).paths_by_datetime

    def _load_vehicle_data_bucket(self, vehicle_data_path: Path) -> dict[str, Vehicle]:
        with open(vehicle_data_path, "r", encoding="utf-8") as file:
            raw_data = json.load(file)

        vehicles: dict[str, Vehicle] = {}
        for internal_name, vehicle_data in raw_data.items():
            try:
                # Pydantic will automatically convert string enum values to actual enums
                vehicle = Vehicle.model_validate(vehicle_data)
                vehicles[internal_name] = vehicle
            except Exception as e:
                logger.error(f"Failed to load vehicle {internal_name}: {e}")

        logger.info(f"Loaded {len(vehicles)} vehicles from {vehicle_data_path}")
        return vehicles

    def _get_vehicle_data_bucket(self, search_datetime: datetime) -> dict[str, Vehicle]:
        """
        Get the vehicle data bucket for a specific datetime, loading it on first use.
        """
        if not self._vehicle_data_datetimes:
            logger.warning(
                "No processed vehicle data buckets found for search datetime %s; returning empty vehicle data.",
                search_datetime,
            )
            return {}

        selected_data_path = self._vehicle_data_index.get_file_path(search_datetime)
        best_datetime_bucket = next(
            (
                bucket
                for bucket, data_path in self._vehicle_data_paths.items()
                if data_path == selected_data_path
            ),
            self._vehicle_data_datetimes[0],
        )
        if best_datetime_bucket not in self._vehicle_data:
            vehicle_data_path = self._vehicle_data_paths[best_datetime_bucket]
            self._vehicle_data[best_datetime_bucket] = self._load_vehicle_data_bucket(vehicle_data_path)

        return self._vehicle_data[best_datetime_bucket]

    def get_vehicles_by_name(
        self,
        name: str,
        *,
        country: Optional[Country] = None,
        exact_match: bool = False,
        search_datetime: Optional[datetime] = None,
    ) -> list[Vehicle]:
        """
        Find vehicles by name.

        Args:
            name: Name or partial name of the vehicle to search for.
            country: Optional country to filter by.
            exact_match: Whether to require an exact match (default is False, which allows partial matches).
            search_datetime: Optional datetime to filter vehicles available up to that date (default is None, which uses the latest data).

        Returns:
            List of matching Vehicle objects
        """
        search_vehicle_name = name.strip().lower()
        search_vehicle_country = country
        vehicle_matches = []

        # Check if name contains country specification in format "Name (Country)"
        country_match_candidate = self.VEHICLE_NAME_COUNTRY_REGEX.match(search_vehicle_name)
        country_match_found = False
        if country_match_candidate:
            # Validate the country
            country_name_candidate = country_match_candidate.group(2).strip()
            if country_name_candidate:
                try:
                    search_vehicle_country = Country.get_country_by_name(country_name_candidate)
                    country_match_found = True
                except ValueError:
                    logger.warning(f"Invalid country name '{country_name_candidate}' in vehicle name '{name}'")

            # If a valid country was found, then we can also use the extracted name when searching
            if country_match_found:
                search_vehicle_name = country_match_candidate.group(1).strip().lower()

        # Strip quotes and empty parentheses from the name for improved searching
        search_vehicle_name = search_vehicle_name.replace('"', "")
        search_vehicle_name = search_vehicle_name.replace("()", "")

        # Find the most recent vehicle data up to the search datetime
        search_datetime = search_datetime or datetime.now()
        vehicle_data = self._get_vehicle_data_bucket(search_datetime)

        for candidate_vehicle in vehicle_data.values():
            candidate_vehicle_name = candidate_vehicle.name.lower()

            if exact_match:
                if search_vehicle_name == candidate_vehicle_name and (
                    search_vehicle_country is None or search_vehicle_country == candidate_vehicle.country
                ):
                    vehicle_matches.append(candidate_vehicle)
            else:
                if search_vehicle_name in candidate_vehicle_name and (
                    search_vehicle_country is None or search_vehicle_country == candidate_vehicle.country
                ):
                    vehicle_matches.append(candidate_vehicle)

        return vehicle_matches

    def get_vehicles_by_internal_name(
        self, internal_name: str, *, search_datetime: Optional[datetime] = None
    ) -> Optional[Vehicle]:
        """
        Get a vehicle by its internal name.
        """
        search_datetime = search_datetime or datetime.now()
        vehicle_data = self._get_vehicle_data_bucket(search_datetime)

        return vehicle_data.get(internal_name)

    def get_all_vehicles(self, *, search_datetime: Optional[datetime] = None) -> dict[str, Vehicle]:
        """
        Get all loaded vehicles.
        """
        search_datetime = search_datetime or datetime.now()
        vehicle_data = self._get_vehicle_data_bucket(search_datetime)

        return vehicle_data

    def get_vehicles_by_country(self, country: Country, *, search_datetime: Optional[datetime] = None) -> list[Vehicle]:
        """
        Get all vehicles from a specific country.
        """
        matches = []

        search_datetime = search_datetime or datetime.now()
        vehicle_data = self._get_vehicle_data_bucket(search_datetime)

        for vehicle in vehicle_data.values():
            if vehicle.country == country:
                matches.append(vehicle)

        return matches

    def get_vehicles_by_type(
        self, vehicle_type: VehicleType, *, search_datetime: Optional[datetime] = None
    ) -> list[Vehicle]:
        """
        Get all vehicles of a specific type.
        """
        matches = []

        search_datetime = search_datetime or datetime.now()
        vehicle_data = self._get_vehicle_data_bucket(search_datetime)

        for vehicle in vehicle_data.values():
            if vehicle.vehicle_type == vehicle_type:
                matches.append(vehicle)

        return matches

    def is_vehicle_premium(
        self, vehicle_internal_names: list[str], *, search_datetime: Optional[datetime] = None
    ) -> bool:
        """
        Check if any vehicle in a list of vehicles is premium.
        """

        for internal_name in vehicle_internal_names:
            vehicle = self.get_vehicles_by_internal_name(internal_name, search_datetime=search_datetime)
            if vehicle and vehicle.is_premium:
                return True

        return False
