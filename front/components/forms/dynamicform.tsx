import React, { useEffect, useState } from "react";
import SelectInput  from '../../design-system/inputs/select'
import Input  from '../../design-system/inputs/input'
import Checkbox  from '../../design-system/inputs/checkbox'
import { apiService } from "../../api/api";

import type {Field, FieldType} from '../../types/dynamicform.type'
import CircularButtonSelection from "./circularbutton";
import MultipleTextInput from './multitextinput';
import { H2 } from "../../design-system/text/titles";
import Button from "../../design-system/buttons/main";

type Props = {
  formDefinition: Field[];
  initialValues?: Record<string, FieldType>;
  onChange?: (values: Record<string, FieldType>,error: boolean) => void;

};

type ApiFrom = {
  value : string;
}

// Hors du composant : appelée dès l'initialisation de l'état, pour un champ absent de l'élément enregistré.
const getDefaultValue = (field: Field) => {
  if (field.defaultValue !== undefined) return field.defaultValue;
    switch (field.varType) {
      case "INT":
      case "FLOAT":
        return 0.0;
      case "STR":
        return "";
      case "BOOL":
        return false;
      default:
        return "";
    }
};

const DynamicForm: React.FC<Props> = ({
  formDefinition,
  initialValues = {},
  onChange,
}) => {

  const [autoComplete, setAutoComplete] = useState<boolean>(false);

  const [formData, setFormData] = useState(() =>
    Object.fromEntries(
      formDefinition.map((f) => [
          f.fieldName,
          initialValues[f.fieldName] ?? getDefaultValue(f),
      ])
    )
  );


  const [errors, setErrors] = useState<Record<string, string>>({});


  const getInfoFrom = async (url: string, field: Field) => {
    const baseUrl = apiService.getBaseUrl();
    
    const response = await fetch(`${baseUrl}${url}`);
    if (response.ok) {

      const data: ApiFrom = await response.json();
      handleChange(field, data.value)

    }
  }

  

  useEffect(() => {
    const initialFormData = Object.fromEntries(
      formDefinition.map((f) => [
        f.fieldName,
        initialValues[f.fieldName] ?? f.defaultValue,
      ])
    );
    setFormData(initialFormData);
  }, [formDefinition, initialValues]);


  
  const validate = (field: Field, value: string): string | null => {
    if (field.required===true && value.length===0) return "Parameter required"
    switch (field.varType) {
      case "INT":
        return /^-?\d*$/.test(String(value)) ? null : "Entier attendu";
      case "FLOAT":
        return /^-?\d*(\.\d+)?$/.test(String(value)) ? null : "Nombre réel attendu";
      case "STR":
        return typeof value === "string" ? null : "Texte invalide";
      case "BOOL":
        return value==="1" || value=="0" ? null : "Booléen attendu";
      default:
        return null;
    }
  };

  const handleChange = (field: Field, rawValue: string) => {
    let value: FieldType = rawValue;

    if (field.fieldType === "CHECKBOX") {
      value = rawValue==="1"?true:false;
    }

    const error = validate(field, rawValue);
    setErrors((prev) => ({ ...prev, [field.fieldName]: error || "" }));
    if (!error) {
      if (field.varType === "INT") value = parseInt(value as string)||0;
      else if (field.varType === "FLOAT") value = parseFloat(value as string)||0.0;


    }
      const newFormData = { ...formData, [field.fieldName]: value };
      setFormData(newFormData);
      onChange?.(newFormData, error!==null);

  };

  const circularCallBack = (name: string, values: boolean[])  => {
    const newFormData = { ...formData, [name]:values};
    setFormData(newFormData);
    onChange?.(newFormData, false)
  }

  const multipleInputCallback = (name: string, values: string[])  => {
    const newFormData = { ...formData, [name]:values};
    setFormData(newFormData);
    onChange?.(newFormData, false)
  }
  
  const autoCompleteForm = (url:string) => {
    console.log(url);
  }

  return (
    <form >
     
      {formDefinition.map((field) => {
        const value = formData[field.fieldName];
        const error = errors[field.fieldName];
        if (field.fieldType=="AUTOCOMPLETE") {
          if (!autoComplete) setAutoComplete(true); 
          return (<div className="flex justify-center items-center"><Button  onClick={() => { autoCompleteForm(field.getInfoFrom as string)}} className="ml-4" type="button">AutoComplete</Button></div>)
        } 


        return (
          <div key={field.fieldName} style={{ marginBottom: "1rem" }}>


          {field.fieldType === "SEPARATOR" ? (

              <H2>{field.description}</H2>
          ):(
            <label className="text-white mb-1">{field.description} :  </label>
          )}


            {field.fieldType === "INPUT" && (
              <Input
                type="text"
                value={value as string}
                onChange={(e) => handleChange(field, e.target.value)}
              />
            )}

            {field.getInfoFrom && (
              <Button  className="ml-4" type="button" onClick={(e) => { e.stopPropagation(); getInfoFrom(field.getInfoFrom as string,field)}}>Get info from server</Button>
            )}

            {field.fieldType === "SELECT" && (
              <SelectInput
                value={value as string}
                onChange={(e) => handleChange(field, e.target.value)}
              >
                {field.possibleValue?.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </SelectInput>
            )}

            {field.fieldType === "CHECKBOX" && (
              <Checkbox
                
                checked={value===true}
                onChange={(e) => handleChange(field, e.target.checked ? '1':'0')}
              />
            )}

            {field.fieldType=="CIRCULAR" && (
              <div><CircularButtonSelection callBack={circularCallBack} name={field.fieldName} selectedButtons={value as boolean[]}></CircularButtonSelection></div>
            )}
             {field.fieldType=="MULTIPLEINPUT" && (
              <div><MultipleTextInput initialValues={value as string[]} onChange={multipleInputCallback} name={field.fieldName}></MultipleTextInput></div>
            )}
            {error && <div className="text-red-400 text-sm mt-1">{error}</div>}
          </div>
        );
      })}

    </form>
  );
};

export default DynamicForm;
