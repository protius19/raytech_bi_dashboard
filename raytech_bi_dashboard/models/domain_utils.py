"""Domains as plain lists: they are sent to the browser, which opens the records behind a number."""
from odoo.fields import Domain

TRUE_DOMAIN = list(Domain.TRUE)
FALSE_DOMAIN = list(Domain.FALSE)


def AND(domains):
    return list(Domain.AND(domains))


def OR(domains):
    return list(Domain.OR(domains))


def normalize_domain(domain):
    return list(Domain(domain))
