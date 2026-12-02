Data can be extracted from the API by running queries against the GraphQL
endpoint. For example, to query the name of all current IT systems available in
MO:

```bash
# bash
curl -X POST -H "Content-Type: application/json" --json \
     -H "Authorization: Bearer ..." \
     --data '{"query": "{itsystems {objects {current {name}}}}"}' \
     https://example.com/mo/graphql/v30
```

```pwsh
# Powershell
(Invoke-Webrequest https://example.com/mo/graphql/v30 `
    -Body '{"query": "{itsystems {objects {current {name}}}}"}' `
    -Method 'POST' -ContentType 'application/json' `
    -Headers @{ Authorization = "Bearer ..." } `
).Content
```

Both of which will return a JSON response similar to:

```json
{
  "data": {
    "itsystems": {
      "objects": [
        {
          "current": {
            "name": "SAP"
          }
        },
        {
          "current": {
            "name": "Office365"
          }
        }
      ]
    }
  }
}
```

Similarly data can be changed by running a mutation instead of a query on the
same GraphQL endpoint.

To get GraphQL calls executed the caller must include a sufficiently privileged
access token in the `Authorization` header. For details on how to acquire such
a token, please read the [Authentication documentation](../iam/auth.md).
