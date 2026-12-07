# Output power

## Screening threshold

Every port must deliver at least 13.0 dBm (`MIN_OUTPUT_DBM`) at 25 C. The check is
`check_output_power` in `netlab/power.py`; a port below the limit raises `PowerBelowThreshold`.

## Temperature compensation

Laser output falls by about 0.05 dB per degree C above 25 C (`TEMP_COEFF_DB_PER_C`). During
heat-soak screening at 72.5 C the allowed minimum is therefore lower:
`threshold_at(72.5)` = 10.6 dBm.

Screening at high temperature must use the compensated threshold. Using the flat 13.0 dBm limit
at 72.5 C fails healthy ports.

## Link margin

`link_margin_db(output_dbm, loss_db)` is the power left after fiber and connector loss, measured
against the receiver sensitivity (-14 dBm). A negative margin means the link will not come up.

## Units

All power values are in dBm. Convert milliwatt readings with `mw_to_dbm` before any check;
a value above 20 dBm almost always means a reading was recorded in mW by mistake.
