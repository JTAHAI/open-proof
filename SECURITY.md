# Security

## Running the suite safely

An adapter is code. Running someone else's adapter means running their code on your machine, and two
oracles also run code the system wrote. Open Proof fences systems in (own process, authenticated harness
API, network namespace on Linux), but it is not a sandbox against a determined attacker. For any adapter you
did not write, run the suite inside a container or a throwaway VM, as a user with access to nothing else.

Do not run the harness as root. The Linux sandbox maps the system's user to the user who started the
harness, so ordinary file permissions are one of its layers; as root, anything root can read on the mounted
system folders becomes readable too.

## Reporting a problem

If you find a way for a system to read ground truth, alter its own grading records, leave the network fence
unnoticed, or forge a bundle that validates, please open a private security advisory on this repository
rather than a public issue. Include the adapter or steps that show it.
