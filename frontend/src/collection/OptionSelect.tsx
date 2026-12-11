import { useTranslation } from 'react-i18next';
import { Field } from '@/components/ui/Field';
import { Select } from '@/components/ui/Select';
import { useEnumLabel } from '@/i18n';

type OptionSelectProps = {
  kind: 'condition' | 'language';
  label: string;
  options: string[];
  disabled: boolean;
} & (
  | { required?: false; value: string | null; onChange: (next: string | null) => void }
  /** A value is needed (the add dialog, feedback 2026-12-10 S11): no "Not set" choice. */
  | { required: true; value: string; onChange: (next: string) => void }
);

/**
 * Condition / language `Select`, with an empty choice unless `required`; keeps a stored value
 * that is not listed.
 */
export function OptionSelect(props: OptionSelectProps) {
  const { kind, label, value, options, disabled } = props;
  const { t } = useTranslation('collection');
  const { label: enumLabel } = useEnumLabel();
  const listed = value !== null && !options.includes(value) ? [value, ...options] : options;
  return (
    <Field label={label} required={props.required}>
      {(control) => (
        <Select
          {...control}
          value={value ?? ''}
          disabled={disabled}
          onChange={(event) => {
            const next = event.target.value;
            if (props.required) props.onChange(next);
            else props.onChange(next === '' ? null : next);
          }}
        >
          {!props.required && <option value="">{t('line.noValue')}</option>}
          {listed.map((option) => (
            <option key={option} value={option}>
              {enumLabel(kind, option)}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );
}
