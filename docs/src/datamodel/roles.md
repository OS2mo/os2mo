# Rollestyring

For at forstå rollestyring i MO, er der 4 objekttyper, man skal forstå.

**IT Systemer** definerer hvilke eksterne _IT systemer_ der findes. Der vil typisk
være få som f.eks. "Active Directory".

**IT brugere** repræsenterer brugere i et _IT system_. De er knyttet til en
person, et engagement eller en [organisationsenhed](./orgunits.md). Man vil
typisk oprette mange _IT brugere_ eller løbende importere dem automatisk.

**Roller** er [klasser](./classes.md) i `role` [facetten](./facets.md), som
desuden er knyttet til et _IT system_. De repræsenterer hvilke diskrete adgange
man kan have i _IT systemet_. Et simpelt _IT system_ kan f.eks. have "Læseadgang"
og "Skriveadgang".

**Rollebindinger** tildeler en _rolle_ til en _IT bruger_.
