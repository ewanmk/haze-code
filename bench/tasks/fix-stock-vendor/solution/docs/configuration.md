# Configuration

`data/config.json` is optional.

| key                           | default | meaning                                                 |
|-------------------------------|---------|---------------------------------------------------------|
| currency                      | `EUR`   | shown in reports                                        |
| default_vendor_lead_days    | `7`     | used when a vendor has no lead time of its own        |
| preferred_vendor            | `""`    | listed first in the low-stock report                    |
| low_stock_factor              | `1.0`   | multiplies every product's reorder level                |
