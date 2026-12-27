"""Device-independent checks. No transport is opened."""
from unittest.mock import Mock

import pytest
from laserwerk.grbl.driver import GrblDriver, GrblError
from laserwerk.transport import Transport


def test_stale_order_and_unapproved_changes_never_reach_transport():
    transport = Mock(spec=Transport)
    driver = GrblDriver(transport)
    with driver.order():
        driver.stop_count += 1
        with pytest.raises(GrblError, match="Vorher gestoppt"):
            driver._queue_line("G90")
    with pytest.raises(GrblError, match="Maschineneinstellungen"):
        driver._queue_line("$100=123")
    transport.write.assert_not_called()
    transport.write_checked.assert_not_called()
    transport.open.assert_not_called()
