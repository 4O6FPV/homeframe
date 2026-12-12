import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  einkDisplays: vi.fn(),
  listRooms: vi.fn(),
  claimEink: vi.fn(),
  addEsphomeEink: vi.fn(),
  deleteEink: vi.fn(),
  newEinkKey: vi.fn(),
  einkConfig: vi.fn(),
  patchEink: vi.fn(),
  addEinkReader: vi.fn(),
}));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('./ui/confirm', () => ({ confirmDialog: vi.fn(async () => true) }));

import { ago, clamp, Eink, interval, notesFrom } from './Eink';
import type { EinkDisplay, EinkListing } from '../api/eink';

const REFRESH = {
  day_seconds: 900, active_seconds: 300, away_seconds: 3600, night_start: '23:00', night_end: '06:00',
  follow_sleep_state: true, low_battery: 20,
  urgent_severity: 'critical' as const, urgent_seconds: 300, urgent_per_alert: 3, urgent_per_day: 12,
};

function display(overrides: Partial<EinkDisplay>): EinkDisplay {
  return {
    id: 'hall', name: 'Hall', kind: 'eink', protocol: 'trmnl', model: 'trmnl_og', model_name: 'TRMNL (7.5", 800x480)',
    status: 'active', width: 800, height: 480, levels: 2, dither: 'ordered', image_format: 'png', room_id: 'hall',
    board_id: null, refresh: REFRESH, notes: [], note_override: null, mac: 'AA:BB:CC:DD:EE:01', code: null, has_key: true,
    last_seen: new Date().toISOString(), firmware: '1.8.18', battery_voltage: 3.95, battery_percent: 81,
    charging: false, rssi: -60, last_refresh_seconds: 900, last_refresh_reason: 'daytime',
    ...overrides,
  };
}

const LISTING: EinkListing = {
  displays: [
    display({ id: 'trmnl-0001', name: 'TRMNL EE:01', status: 'pending', code: 'K7Q2MX', room_id: null }),
    display({}),
    display({ id: 'kitchen-e-ink', name: 'Kitchen e-ink', protocol: 'esphome', model: 'reterminal_e1001',
      model_name: 'Seeed reTerminal E1001', mac: null, room_id: 'kitchen', last_refresh_seconds: 300,
      last_refresh_reason: 'someone is in the room' }),
  ],
  models: [
    { id: 'trmnl_og', name: 'TRMNL', protocol: 'trmnl', width: 800, height: 480, levels: 2, note: '' },
    { id: 'reterminal_e1001', name: 'Seeed reTerminal E1001', protocol: 'esphome', width: 800, height: 480, levels: 2, note: '' },
    { id: 'waveshare_75_esp32', name: 'Waveshare 7.5"', protocol: 'esphome', width: 800, height: 480, levels: 2, note: '' },
  ],
  esphome_models: ['reterminal_e1001', 'waveshare_75_esp32'],
  sizes: [{ width: 800, height: 480 }, { width: 1872, height: 1404 }, { width: 296, height: 128 }],
  defaults: REFRESH,
};

const ROOMS = [
  { id: 'hall', name: 'Hall', occupancy_sources: [] },
  { id: 'kitchen', name: 'Kitchen', occupancy_sources: [] },
];

const KEYED = {
  display: display({ id: 'office-e-ink', name: 'Office e-ink', protocol: 'esphome' }),
  key: 'hfe_secret',
  secrets: 'homeframe_eink_key_office_e_ink: "hfe_secret"\n',
  yaml: 'substitutions:\n  name: homeframe-office-e-ink\n',
};

describe('Screens → E-ink', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.einkDisplays.mockResolvedValue(LISTING);
    mocks.listRooms.mockResolvedValue({ rooms: ROOMS });
    mocks.claimEink.mockResolvedValue({ display: display({ name: 'Landing' }) });
    mocks.addEsphomeEink.mockResolvedValue(KEYED);
    mocks.deleteEink.mockResolvedValue({ deleted: 'hall' });
    mocks.newEinkKey.mockResolvedValue(KEYED);
    mocks.einkConfig.mockResolvedValue('substitutions:\n  name: homeframe-kitchen-e-ink\n');
    mocks.patchEink.mockResolvedValue({ display: display({}) });
  });

  it('shows no displays as an empty state whose action focuses the code field', async () => {
    mocks.einkDisplays.mockResolvedValue({ ...LISTING, displays: [] });
    const { container } = render(<Eink dashboards={[]} />);
    await screen.findByText('No e-ink displays yet');
    const empty = container.querySelector('[data-empty-state]') as HTMLElement;
    fireEvent.click(within(empty).getByRole('button', { name: 'Add a TRMNL display' }));
    expect(document.activeElement).toBe(screen.getByLabelText('The code it shows'));
  });

  it('sets the notes along the bottom, the override, its language, and early wakes', async () => {
    render(<Eink dashboards={[]} />);
    const hall = await screen.findByRole('listitem', { name: 'Hall' });
    fireEvent.click(Array.from(hall.querySelectorAll('button')).find((b) => b.textContent === 'Settings')!);
    fireEvent.change(screen.getByLabelText(/Notes along the bottom/), {
      target: { value: 'First note\n\n  Second note  \n' },
    });
    fireEvent.change(screen.getByLabelText(/Show this note instead/), { target: { value: 'Just today' } });
    fireEvent.change(screen.getByLabelText(/Wake early for alerts/), { target: { value: 'warning' } });
    fireEvent.change(screen.getByLabelText('Early wakes per day'), { target: { value: '99' } });
    // Its own language: the house's by default, any catalog language, Arabic's digits too.
    const language = screen.getByLabelText('Language on this display') as HTMLSelectElement;
    expect(language.value).toBe('');
    expect(Array.from(language.options).map((option) => option.value)).toEqual(expect.arrayContaining(['', 'en-GB', 'ar', 'ar-u-nu-arab']));
    fireEvent.change(language, { target: { value: 'en-GB' } });
    fireEvent.click(screen.getByLabelText('Large text'));
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }));
    await waitFor(() => expect(mocks.patchEink).toHaveBeenCalled());
    expect(mocks.patchEink).toHaveBeenCalledWith('hall', {
      notes: ['First note', 'Second note'],
      note_override: 'Just today',
      locale: 'en-GB',
      large_text: true,
      refresh: { ...REFRESH, urgent_severity: 'warning', urgent_per_day: 48 },
    });
    expect(await screen.findByText(/Saved/)).toBeTruthy();
  });

  it('refuses a note that is too long', async () => {
    render(<Eink dashboards={[]} />);
    const hall = await screen.findByRole('listitem', { name: 'Hall' });
    fireEvent.click(Array.from(hall.querySelectorAll('button')).find((b) => b.textContent === 'Settings')!);
    fireEvent.change(screen.getByLabelText(/Notes along the bottom/), { target: { value: 'x'.repeat(121) } });
    expect(screen.getByText(/A note is over 120 characters/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save settings' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('flags a display that has missed its check-ins as overdue', async () => {
    mocks.einkDisplays.mockResolvedValue({ ...LISTING, displays: [display({ overdue: true })] });
    render(<Eink dashboards={[]} />);
    expect(await screen.findByText('Overdue')).toBeTruthy();
  });

  it('lists the displays, the waiting one with its code', async () => {
    render(<Eink dashboards={[]} />);
    expect(await screen.findByText('Waiting — code K7Q2MX')).toBeTruthy();
    expect(screen.getByText(/waiting to be added/)).toBeTruthy();
    const kitchen = screen.getByRole('listitem', { name: 'Kitchen e-ink' });
    expect(kitchen.textContent).toContain('next in 5 min (someone is in the room)');
    expect(kitchen.textContent).toContain('battery 81%');
    expect(kitchen.textContent).toContain('Kitchen');
  });

  it('focuses the display its link names (#/screens/eink/<id>)', async () => {
    render(<Eink dashboards={[]} focus="kitchen-e-ink" />);
    const kitchen = await screen.findByRole('listitem', { name: 'Kitchen e-ink' });
    await waitFor(() => expect(kitchen.contains(document.activeElement)).toBe(true));
  });

  it('adds a TRMNL by the code it shows, with its room', async () => {
    render(<Eink dashboards={[]} />);
    await screen.findByText('Waiting — code K7Q2MX');
    fireEvent.change(screen.getByLabelText('The code it shows'), { target: { value: 'k7q2mx' } });
    const form = document.getElementById('eink-add-trmnl')!;
    fireEvent.change(form.querySelectorAll('input')[1]!, { target: { value: 'Landing' } });
    fireEvent.change(form.querySelectorAll('select')[0]!, { target: { value: 'hall' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add display' }));
    await waitFor(() => expect(mocks.claimEink).toHaveBeenCalled());
    expect(mocks.claimEink).toHaveBeenCalledWith({ code: 'K7Q2MX', name: 'Landing', room_id: 'hall', board_id: undefined });
    expect(await screen.findByText(/Landing is added/)).toBeTruthy();
  });

  it('says why a code was refused', async () => {
    const { ApiError } = await import('../api');
    mocks.claimEink.mockRejectedValue(new ApiError('No display is waiting with that code.', 404));
    render(<Eink dashboards={[]} />);
    await screen.findByText('Waiting — code K7Q2MX');
    fireEvent.change(screen.getByLabelText('The code it shows'), { target: { value: 'ZZZZZZ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add display' }));
    expect(await screen.findByText('No display is waiting with that code.')).toBeTruthy();
  });

  it('adds an ESPHome display and shows its key and config once', async () => {
    render(<Eink dashboards={[]} />);
    await screen.findByText('Waiting — code K7Q2MX');
    const form = document.getElementById('eink-add-esphome')!;
    fireEvent.change(form.querySelectorAll('input')[0]!, { target: { value: 'Office e-ink' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add and make its config' }));
    await waitFor(() => expect(mocks.addEsphomeEink).toHaveBeenCalled());
    expect(mocks.addEsphomeEink).toHaveBeenCalledWith({
      name: 'Office e-ink', model: 'reterminal_e1001', server: window.location.origin,
      room_id: undefined, board_id: undefined,
    });
    const secrets = (await screen.findByLabelText("For ESPHome's secrets.yaml")) as HTMLTextAreaElement;
    expect(secrets.value).toContain('hfe_secret');
    expect((screen.getByLabelText("The device's config") as HTMLTextAreaElement).value).toContain('homeframe-office-e-ink');
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(await screen.findByText('Waiting — code K7Q2MX')).toBeTruthy();
    expect(screen.queryByText(/hfe_secret/)).toBeNull();
  });

  it('previews a display and shows an ESPHome config without its key', async () => {
    render(<Eink dashboards={[]} />);
    const kitchen = await screen.findByRole('listitem', { name: 'Kitchen e-ink' });
    fireEvent.click(kitchen.querySelector('button')!);
    const image = await screen.findByAltText('What Kitchen e-ink shows') as HTMLImageElement;
    expect(image.src).toContain('/api/eink/displays/kitchen-e-ink/preview.png');
    fireEvent.click(screen.getAllByRole('button', { name: 'Config' })[0]!);
    await waitFor(() => expect(mocks.einkConfig).toHaveBeenCalledWith('kitchen-e-ink', window.location.origin));
    expect(((await screen.findByLabelText("Kitchen e-ink's config")) as HTMLTextAreaElement).value)
      .toContain('homeframe-kitchen-e-ink');
  });

  it('previews a display not added yet in a language of its own (#95)', async () => {
    render(<Eink dashboards={[]} />);
    const image = await screen.findByAltText('E-ink preview, 800 by 480') as HTMLImageElement;
    expect(image.src).not.toContain('locale=');
    fireEvent.change(screen.getByLabelText('Language'), { target: { value: 'en-GB' } });
    expect(image.src).toContain('locale=en-GB');
  });

  it('removes a display after asking', async () => {
    render(<Eink dashboards={[]} />);
    const hall = await screen.findByRole('listitem', { name: 'Hall' });
    const remove = Array.from(hall.querySelectorAll('button')).find((b) => b.textContent === 'Remove')!;
    fireEvent.click(remove);
    await waitFor(() => expect(mocks.deleteEink).toHaveBeenCalledWith('hall'));
    expect(mocks.einkDisplays).toHaveBeenCalledTimes(2);
  });

  it('draws the preview at the size and greys picked', async () => {
    render(<Eink dashboards={[]} />);
    await screen.findByText('Waiting — code K7Q2MX');
    const form = document.getElementById('eink-preview')!;
    const [size, greys] = Array.from(form.querySelectorAll('select'));
    fireEvent.change(size!, { target: { value: '1872x1404' } });
    fireEvent.change(greys!, { target: { value: '16' } });
    const image = screen.getByAltText('E-ink preview, 1872 by 1404') as HTMLImageElement;
    expect(image.src).toContain('width=1872');
    expect(image.src).toContain('height=1404');
    expect(image.src).toContain('levels=16');
  });

  it('says when the list cannot be read', async () => {
    mocks.einkDisplays.mockRejectedValue(new Error('offline'));
    render(<Eink dashboards={[]} />);
    expect(await screen.findByText('Could not read the displays: offline')).toBeTruthy();
  });
});

describe('the settings helpers', () => {
  it('reads notes one a line, blanks dropped', () => {
    expect(notesFrom(' a \n\nb\n')).toEqual(['a', 'b']);
  });

  it('clamps numbers', () => {
    expect(clamp(5, 1, 10, 3)).toBe(5);
    expect(clamp(50, 1, 10, 3)).toBe(10);
    expect(clamp(Number.NaN, 1, 10, 3)).toBe(3);
  });
});

describe('the words for times', () => {
  it('says intervals plainly', () => {
    expect(interval(null)).toBe('—');
    expect(interval(45)).toBe('45 s');
    expect(interval(900)).toBe('15 min');
    expect(interval(3600)).toBe('1 h');
    expect(interval(5400)).toBe('1 h 30 min');
  });

  it('says how long ago', () => {
    const now = Date.parse('2026-10-31T12:00:00Z');
    expect(ago(null, now)).toBe('never');
    expect(ago('2026-10-31T11:59:40Z', now)).toBe('just now');
    expect(ago('2026-10-31T11:48:00Z', now)).toBe('12 min ago');
    expect(ago('2026-10-31T09:00:00Z', now)).toBe('3 h ago');
    expect(ago('2026-10-28T12:00:00Z', now)).toBe('3 days ago');
  });

  describe('a Kindle or Kobo (#148)', () => {
    const READERS: EinkListing = {
      ...LISTING,
      displays: [
        display({ id: 'hall-kindle', name: 'Hall Kindle', model: 'kindle_300', model_name: 'Kindle Paperwhite',
          reader: 'kindle', rotation: 0, width: 1072, height: 1448, levels: 16, image_format: 'png8' }),
      ],
      models: [
        ...LISTING.models,
        { id: 'kindle_300', name: 'Kindle Paperwhite (7th to 10th generation) or Voyage', protocol: 'trmnl', width: 1072,
          height: 1448, levels: 16, note: 'Built from the client\'s source; not yet run on a real reader.', reader: 'kindle' },
        { id: 'kobo_libra', name: 'Kobo Libra 2 or Libra Colour', protocol: 'trmnl', width: 1264, height: 1680, levels: 16,
          note: 'A Libra Colour is drawn in grays.', reader: 'kobo' },
      ],
      reader_clients: {
        kindle: { name: 'TRMNL for Kindle', url: 'https://github.com/usetrmnl/trmnl-kindle', needs: 'A jailbroken Kindle with KUAL.' },
        kobo: { name: 'TRMNL for Kobo', url: 'https://github.com/usetrmnl/trmnl-kobo', needs: 'NickelMenu on the Kobo.' },
        koreader: { name: 'TRMNL for KOReader', url: 'https://github.com/usetrmnl/trmnl-koreader', needs: 'KOReader.' },
      },
    };
    const READER_KEYED = {
      display: display({ id: 'kobo', name: 'Kobo', reader: 'kobo' }),
      key: 'hfe_secret',
      client: READERS.reader_clients!.kobo,
      setup: [{ file: 'config.json', text: '{\n  "TrmnlToken": "hfe_secret"\n}' }],
    };

    beforeEach(() => {
      vi.clearAllMocks();
      mocks.einkDisplays.mockResolvedValue(LISTING);
      mocks.listRooms.mockResolvedValue({ rooms: ROOMS });
      mocks.patchEink.mockResolvedValue({ display: display({}) });
    });

    it('says it is untested and what the reader needs, then shows its key once in the client\'s files', async () => {
      mocks.einkDisplays.mockResolvedValue(READERS);
      mocks.addEinkReader.mockResolvedValue(READER_KEYED);
      render(<Eink dashboards={[]} />);
      const form = await screen.findByRole('region', { name: 'Add a Kindle or Kobo' });
      expect(within(form).getByText(/Not yet run on a real reader/)).toBeTruthy();
      expect(form.textContent).toContain('A jailbroken Kindle with KUAL.');
      const add = within(form).getByRole('button', { name: 'Add and show its key' }) as HTMLButtonElement;
      expect(add.disabled).toBe(true);
      fireEvent.change(within(form).getByRole('textbox', { name: /^Name/ }), { target: { value: 'Kobo' } });
      fireEvent.change(within(form).getByRole('combobox', { name: /^Reader/ }), { target: { value: 'kobo_libra' } });
      expect(form.textContent).toContain('NickelMenu on the Kobo.');
      fireEvent.click(add);
      await waitFor(() => expect(mocks.addEinkReader).toHaveBeenCalledWith(expect.objectContaining({
        name: 'Kobo', model: 'kobo_libra', server: window.location.origin,
      })));
      const reveal = await screen.findByRole('region', { name: 'Kobo: what to put on the reader' });
      expect((within(reveal).getByLabelText('config.json') as HTMLTextAreaElement).value).toContain('hfe_secret');
      fireEvent.click(within(reveal).getByRole('button', { name: 'Done' }));
      await screen.findByRole('region', { name: 'Add a Kindle or Kobo' });
    });

    it('turns a reader\'s picture, and makes it a new key', async () => {
      mocks.einkDisplays.mockResolvedValue(READERS);
      mocks.newEinkKey.mockResolvedValue(READER_KEYED);
      render(<Eink dashboards={[]} />);
      const row = await screen.findByRole('listitem', { name: 'Hall Kindle' });
      expect(within(row).getByText('Kindle')).toBeTruthy();
      fireEvent.click(Array.from(row.querySelectorAll('button')).find((b) => b.textContent === 'Settings')!);
      fireEvent.change(within(row).getByRole('combobox', { name: /^Turned/ }), { target: { value: '90' } });
      await waitFor(() => expect(mocks.patchEink).toHaveBeenCalledWith('hall-kindle', { rotation: 90 }));
      fireEvent.click(within(row).getByRole('button', { name: 'New key' }));
      await screen.findByRole('region', { name: 'Kobo: what to put on the reader' });
    });

    it('offers no reader on a server that knows none', async () => {
      render(<Eink dashboards={[]} />);
      await screen.findByRole('listitem', { name: 'Hall' });
      expect(screen.queryByRole('region', { name: 'Add a Kindle or Kobo' })).toBeNull();
    });
  });
});
