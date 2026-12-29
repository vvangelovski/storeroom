<img src="icon.svg" width="80" height="80" alt="Storeroom logo">

# Storeroom

Versioned documents and recoverable uploads for Django applications.

## M1 comparison

[Experiment, setup and results](experiments/m1/README.md) · We tested FileField, django-attachments-framework and two staged upload variants on local disk and RustFS via django-storages. All four retrieved the signed revision after a correction. Only the staged variants retained enough business metadata to recover automatically after rollback and detect changed bytes.
