# stockroom

Stock keeping for a small hardware wholesaler: products, suppliers, purchase orders, delivery imports and a few reports.

    python -m stockroom.cli --data data products
    python -m stockroom.cli --data data suppliers
    python -m stockroom.cli --data data order S001 BLT-M8=500 NUT-M8=500
    python -m stockroom.cli --data data import-delivery data/delivery.csv
    python -m stockroom.cli --data data import-delivery data/delivery.csv --supplier S002
    python -m stockroom.cli --data data report valuation
    python -m stockroom.cli --data data report low-stock --supplier S001
    python -m stockroom.cli --data data report on-order

More in `docs/`.
