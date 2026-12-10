---
title: "CRTE Exam Review: An Honest Take from a CAPE Student"
date: 2026-12-10
tags: [crte, active-directory, certification, cape, red-team]
summary: "Passed the CRTE without touching the official lab or course material, prepared entirely through HTB CAPE and Pro Labs. What the exam actually is, how it went, and whether it is worth your money."
draft: false
home: false              # keep it off the landing page 'latest' list
---

I recently passed the Certified Red Team Expert (CRTE) exam from Altered
Security. In this post I share my honest opinion of the certification, how I
prepared, and what to expect on exam day.

## My Background

I started learning Active Directory exploitation in June 2026. A month later I
began the CRTP content, and soon after I passed the exam and earned the CRTP
certification.

After that I moved straight to the HTB Certified Active Directory Pentesting
Expert (CAPE) path on Hack The Box. Over about four months I completed 12 of
the 15 modules (around 80% of the path). Alongside CAPE, I kept practicing on
HTB machines and Pro Labs to stay sharp on real-world AD attack chains.

My original plan was to take the CAPE exam first and then the CRTE. When I
looked at the CRTE syllabus, though, I found that CAPE already covered most of
it. Between that and all the hands-on practice from machines and Pro Labs, I
felt confident I could pass the CRTE on my first try without the official lab
or course material.

To be honest: I did not complete the CRTE lab or study its course content. The
Altered Security teaching style does not suit me personally. It leans heavily
on handing you tools and walkthroughs, and I prefer to understand the
underlying techniques and build my own methodology. My approach was to learn on
Hack The Box and then validate my skills with industry-recognized
certifications from other vendors.

## Exam Overview

### Environment

The exam is a multi-forest Active Directory environment. You start with RDP
access to a domain-joined machine (the exam VM). Your goal is to compromise
every machine in the environment and get command execution on each one.
Administrative privileges are not required on every machine. You must retrieve
and submit the final flag from the last machine to pass.

### Structure

- **Practical phase:** 48 hours of hands-on testing to compromise all target machines.
- **Reporting phase:** 48 more hours to write and submit a professional report.
  The report is mandatory and serves as your proof of compromise.

## My Exam Experience

I had planned to start the exam on a Sunday, but on the Friday night before I
had some free time and decided to start early. I set myself a personal
challenge: do the entire exam from my Linux host and run no attacks from
Windows.

I used `ligolo-ng` to pivot from my Kali machine into the internal exam
network. Within about 15 minutes I had compromised the first machine with
administrative command execution.

The attack path to the second machine was clear, but I ran into technical
issues with the environment and some of my tooling, so I paused for the night.
The next day, during a university lecture, I decided to finish the exam. I
rebuilt my setup and got Domain Admin command execution on the second machine
in under an hour. After a short break once I got home, I kept working steadily
through the environment until I had compromised both forests.

The final machine was the toughest part, mostly because some of the tools I
needed were not readily available on Kali. This is where `bloodyAD` became my
most valuable tool. Whenever I got stuck or started going down a rabbit hole,
bloodyAD let me do the required Active Directory operations manually and keep
moving.

I finished the practical portion in under 10 hours, submitted my report, and
received my result about a week later.

## Difficulty Assessment

The CRTE is not an extremely difficult exam, but it does require:

- A solid, repeatable methodology for attacking Active Directory
- Practical experience with real AD environments
- Strong knowledge of cross-forest attacks and trust abuse, which is essential
  for moving between forests

If you have worked through the CAPE path, the CRTE should feel very
manageable. In my opinion, its difficulty is well below a CAPE module skills
assessment. If you can solve the skills assessment in CAPE's cross-forest
attacks module, you are well prepared for the CRTE.

## Does CAPE Cover Everything in the CRTE?

No. No single course covers everything. But the methodology you build through
CAPE teaches you where to look and how to find the next attack path. With that
foundation and some targeted research during the exam, the gaps are easy to
close.

## Is the CRTE Worth It?

As a practical exam, I think it is worth it. It is a good way to test your
Active Directory attack skills against a fully patched, modern Windows Server
2025 environment.

However, do not expect a true red team exam. Despite the name, defense evasion
requirements are minimal, and you will not need advanced red team tradecraft or
strong evasion skills to pass. Think of it as a solid Active Directory
penetration testing exam, not a red team assessment.

## Final Thoughts

If you already have hands-on AD experience, especially from CAPE or similar
training, the CRTE is a good way to validate your skills and add a recognized
certification to your profile. Focus on building a strong methodology, master
cross-forest attacks, and do not be afraid to fall back on manual exploitation
when your usual tools let you down.
