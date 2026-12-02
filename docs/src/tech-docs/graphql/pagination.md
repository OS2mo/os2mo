The OS2mo GraphQL interface is paginated to handle large data quantities.

All queries should utilize pagination by default, unless the integration
developer can somehow guarantee that the data quantity will never grow
large enough that a query may time out.

In a future GraphQL version a strict timeout may be introduced, to ensure that
all queries execute and return in a reasonable amount of time, thus
necessitating proper use of pagination at that time.
