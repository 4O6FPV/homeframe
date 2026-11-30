/**
 * The guide's first two steps, both away from this page: what to buy (or find
 * in a drawer), and flashing the card with Raspberry Pi Imager — every setting
 * Imager asks for, by the name Imager gives it, with one plain line on why.
 *
 * The room is asked here rather than later because it names the Pi: the
 * hostname typed into Imager is what the next step looks for on the network.
 */

import { useEffect } from 'react';

import { suggestHostname, validHostname } from '../../lib/piSetup';
import { On } from '../guide/GuideStep';
import { Field, Input, Note, Select } from '../ui/ad';
import { Step, type StepProps, useRooms } from './common';

export function NeedStep({ number, go }: StepProps) {
  return (
    <Step
      number={number}
      title="What you need"
      lines={[
        <><On>A Raspberry Pi 4 or 5</On> is best. A Pi 3 works too, with lighter visuals.</>,
        <><On>A screen</On>: any HDMI screen, or a touchscreen (the Raspberry Pi Touch Display, or a USB touchscreen).</>,
        <><On>The Pi's own power supply</On>: 5V 3A USB-C for a Pi 4, 5V 5A (27W) USB-C for a Pi 5, 5V 2.5A micro-USB for a Pi 3. A phone charger is often too weak, and a Pi short of power freezes.</>,
        <><On>A microSD card</On>, 16 GB or more, from a known brand. A cheap card is the most common cause of a slow screen.</>,
        <><On>A computer with Raspberry Pi Imager</On> (free, from raspberrypi.com/software) and a way to put the card in it.</>,
        <>Your <On>Wi-Fi name and password</On>, or a network cable to the Pi.</>,
      ]}
      next={() => go('flash')}
    >
      <Note>About twenty minutes, most of it waiting. You never need a keyboard on the Pi.</Note>
    </Step>
  );
}

export function FlashStep({ number, saved, update, go }: StepProps) {
  const { rooms, error } = useRooms();
  const hostname = saved.hostname ?? '';

  // The first room until one is picked, and its name for the Pi until one is typed.
  useEffect(() => {
    if (!rooms?.length || saved.room) return;
    const first = rooms[0]!;
    update({ room: first.id, hostname: saved.hostname || suggestHostname(first.name) });
  }, [rooms, saved.room, saved.hostname, update]);

  const pickRoom = (id: string) => {
    const name = rooms?.find((room) => room.id === id)?.name ?? id;
    update({ room: id, hostname: suggestHostname(name) });
  };

  return (
    <Step
      number={number}
      title="Prepare the card"
      lines={[
        <>Put the card in your computer and open <On>Raspberry Pi Imager</On>.</>,
        <>For <On>Device</On>, pick your Pi. For <On>Operating System</On>, pick <On>Raspberry Pi OS (other) → Raspberry Pi OS Lite (64-bit)</On>. Lite has no desktop: the screen brings its own.</>,
        <>For <On>Storage</On>, pick the card. Press <On>Next</On>, then <On>Edit settings</On> when it offers to customise the OS.</>,
        <><On>Set hostname</On>: <On>{validHostname(hostname) ? hostname : 'the name below'}</On>. It is the name this page looks for.</>,
        <><On>Set username and password</On>: choose both and keep them to hand. You type them once, in step 4.</>,
        <><On>Configure wireless LAN</On>: your Wi-Fi name, its password, and your country.</>,
        <><On>Set locale settings</On>: your time zone (the screen's clock uses it).</>,
        <>On the <On>Services</On> tab, tick <On>Enable SSH</On> with <On>Use password authentication</On>. That is how this server reaches the Pi.</>,
        <>Press <On>Save</On>, then <On>Yes</On> to write the card. It takes a few minutes.</>,
      ]}
      back={() => go('need')}
      next={() => go('power')}
      nextDisabled={!validHostname(hostname)}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="Room" hint={error ? `Could not read the rooms: ${error}` : 'Where the screen will hang.'}>
          <Select value={saved.room ?? ''} disabled={!rooms?.length} onChange={(event) => pickRoom(event.target.value)}>
            {(rooms ?? []).map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
          </Select>
        </Field>
        <Field
          label="Name for the Pi (hostname)"
          error={hostname && !validHostname(hostname) ? 'Small letters, numbers and dashes only, like kitchen-screen.' : undefined}
        >
          <Input
            mono
            autoComplete="off"
            value={hostname}
            placeholder="kitchen-screen"
            onChange={(event) => update({ hostname: event.target.value.trim().toLowerCase() })}
          />
        </Field>
      </div>
    </Step>
  );
}
