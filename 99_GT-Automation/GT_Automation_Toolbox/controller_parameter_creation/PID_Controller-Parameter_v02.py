# This script is preated to extract pid control parameter form the provided FCCU.gtsub and generate the .json file
# This .json file is given to the software team to use our tunned pid paramter in their model

import os
import sys
import pandas as pd # Importing panda library to manipulate Excel data
import numpy as np
import json
import re
import  tkinter as tk # for GUI for file selection
from tkinter import filedialog, simpledialog
from difflib import SequenceMatcher

#%%
# to select the .gtm file 
# Function to select a file with specified extensions and a custom message
def ChooseFile(file_extension, message="Please select a file"):
    # Initialize tkinter
    root = tk.Tk()
    root.withdraw()  # Hide the main tkinter window

    # Create a custom window for the message
    msg_window = tk.Toplevel(root)
    msg_window.title("File Selection")
    
    # Set a minimum size for the message window
    msg_window.geometry("400x150")  # Width x Height in pixels
    msg_window.resizable(False, False)  # Disable resizing

    # Create a label with custom text
    label = tk.Label(msg_window, text=message, font=("Arial", 12), wraplength=380, justify="center")
    label.pack(pady=20, padx=10)

    # Add an "OK" button to close the message window
    button = tk.Button(msg_window, text="OK", command=msg_window.destroy)
    button.pack(pady=10)

    # Wait for the message window to close before opening the file dialog
    root.wait_window(msg_window)

    # Define filetypes based on the provided extensions
    filetypes = [("Specified File", f"*{file_extension}")]

    # Open file dialog with specified file types
    file_path = filedialog.askopenfilename(
        title="Select a file",
        filetypes=filetypes
    )
    
    root.destroy()  # Close the tkinter root window
    return file_path

# to check the similarity between two name
def similarity(a, b):
    return SequenceMatcher(None, a, b).ratio()
    
# to find the best match from the json naming excel file
def Find_json_name(data_set, GT_name):
    similarity_list = []
    for i in range(len(data_set)): #where data_set is dict with two different column 
        similarity_val = similarity(GT_name, data_set['GT_pidname'][i])
        similarity_list.append(similarity_val)
    location = similarity_list.index(max(similarity_list)) # find the value with maximum similariy & index
    convert_name = data_set['json_pidname'][location] # based on index get the required value form next column
    
    return convert_name

# check the value of PID controller if 'ign' --> 0
def CheckValue(value):
    if value == 'ign':
        value = 0
    elif isinstance(value, str) and '=' in value:
        # Remove the '=' sign and evaluate the expression
        try:
            value = float(eval(value.lstrip('=')))
            print('Converted str to number:', value)
        except Exception as e:
            print('Error evaluating expression:', e)
            # [MinPU401Load] = 10
            if '[MinPU401Load]' in value:
                value = 10
            print("change value from 'None' to apppropriate value")
            # value = None  # Set value to None if there's an error
    return value

# look for the parameter in json file and replace with GT_value # should be deleted
def json_para_val(json_file_path, module, para_name, para_val):
    # Load the JSON file
    with open(json_file_path, "r") as file:
            software_json = json.load(file)
            
    if para_name in software_json["parameters"][module]:
        old_val = software_json["parameters"][module][para_name]
        if 'max_1' in para_name and old_val == 100:
            print(f"{para_name} will be unchanged to {old_val}")
            return None
        else:
            software_json["parameters"][module][para_name] = para_val
        print(f"'{para_name}' value from {old_val} --> '{para_val}'")
    else:
        print(f"'{para_name}' not found in module '{module}'. No changes made.")
        return software_json
    with open(json_file_path, 'w') as edited_file:
        json.dump(software_json, edited_file, indent=4)
    return software_json

#check for the inner/outer circuit for the name
def inner_outer(excel_json_name):
    if excel_json_name[:2] == '_2' or '_2':
       print("The extension must be to 'kp_2' instead of '_2_kp_1'") 
       alert_extension = 10
    return alert_extension

# Specify the section and parameter to update along with the new value
h2mo_section = "h2mo"  # For example, "fcmo1"
parameter_to_update = "nc_lt_pu_3_01_damping_direct"  # The specific parameter inside the section
new_value = "new_value"  # The new value you want to set

# Load the JSON file
with open(r"D:\01_MeOH500\03_PID_values\parambulk_250624.json", "r") as file:
    software_json = json.load(file)

#%% test for the adding .json file get from the software team 
# This script will go through the .json file line-by-line and if the PID controller 
# name found as per match it will replace the value of it with the GT's value if not than leave as it is

software_json = ChooseFile(".json", message="Select the .json file that will be updated")
# ChooseGTM('Select the .json file that will be updated')

#%% Main script for the H2MO part

# In this Excel file the name conversion is stored (e.g. YC-H1.LT.PV.3.01 --> yc_hq_lt_pv_3_01 )
ExcelFilePath = r"D:\Toolbox\02_Python\01_GT-Automation\98_PID_ParameterExtraction\Controllers_list_Rev03-i00.xlsx" # show an "Open" dialog box and return the path to the selected file
print("The naming conversin",ExcelFilePath,"file is used")
# ExcelFilePath = pd.ExcelFile(r"D:\01_MeOH500\01_Piping\CO_Combine_Piping_1.xlsx") # Specify the path to your Excel file
Excel_data = pd.read_excel(ExcelFilePath, sheet_name=None) #, header=None)
json_naming = Excel_data['Sheet1']

gtihome = os.environ['GTIHOME'] # Gets the path where the GT-SUITE is installed
desiredVersionPath = os.path.abspath(gtihome + '/v2025/GTsuite/ext/gtsuite.jar') # Creates the full path of the .jar
sys.path.append(desiredVersionPath) # Adds the Python API from the .jar file to the available libraries
from gtisoft.core.application import Application
app = Application.get_instance(25125)
H2MO_Model = ChooseFile(".gtsub", message="Select H2MO FCCU.gtsub") #r"C:\Users\MARGARETAKOESNADI\Downloads\STA_RunUpCosmos_SG.gtm"

UNITS = app.gtt.units
UNIT_CATEGORIES = app.gtt.unit_categories
h2mo_doc = app.documents.open_document(H2MO_Model)
PIDName = []
Damping = []
KP = []
KI = []
KD = [] 
MAX = []
MIN = []
power = []
# get the names of all PIDController 
# data = {"parameters": {"h2mo": {},"fcmo1": {},"fcmo2": {},"fcmo3": {},"fcmo4": {},"fcmo5": {},"fcmo6": {}}}
H2MO_GT_PID_list = h2mo_doc.parts.find_parts('PIDController') 
# i = 0
for PID_name in H2MO_GT_PID_list:
    # get the PID part name 
    PID_part_name = h2mo_doc.objects.get_object(PID_name.template_name, PID_name.object_name)
    GT_pidname = PID_name.object_name
    if 'MassflowController' in GT_pidname : # this if loop is just to avoid the 'MassflowController'
        continue
    print(GT_pidname)
    if 'EL.PU.3.01' in GT_pidname or 'LT.PU.3.01' in GT_pidname:
        json_pidname = Find_json_name(json_naming, GT_pidname)
        print(GT_pidname,'-', json_pidname)
        PIDName.append(json_pidname)
        continue
    
    if 'amfr_el_heat_2' in GT_pidname:
        GT_pidname = 'amfr_el_heat_outer'
    
    json_pidname = Find_json_name(json_naming, GT_pidname) #this line replace the name based on excel 
    print(GT_pidname,'-', json_pidname)
    PIDName.append(json_pidname)

    #fetching the values of P, I & D
    ProportionalGain = PID_part_name.attribute_values['KP'].get_value()
    ProportionalGain = CheckValue(ProportionalGain)
    if json_pidname[-2:] == '_2':
        GT_KP = json_pidname[:-2] + '_kp_2'
    else:   
        GT_KP = json_pidname + '_kp_1' # + str(ProportionalGain)

    KP.append(ProportionalGain)
    json_para_val(software_json, "h2mo", GT_KP, ProportionalGain)
    
    IntegralGain = PID_part_name.attribute_values['KI'].get_value()
    IntegralGain = CheckValue(IntegralGain)
    if json_pidname[-2:] == '_2':
        GT_KI = json_pidname[:-2] + '_ki_2'
    else:   
        GT_KI = json_pidname + '_ki_1' # + str(IntegralGain)

    KI.append(IntegralGain)
    json_para_val(software_json, "h2mo", GT_KI, IntegralGain)
    
    DerivativeGain = PID_part_name.attribute_values['KD'].get_value()
    DerivativeGain = CheckValue(DerivativeGain)
    if json_pidname[-2:] == '_2':
        GT_KD = json_pidname[:-2] + '_kd_2'
    else:   
        GT_KD = json_pidname + '_kd_1'# + str(DerivativeGain)
        
    KD.append(DerivativeGain)
    json_para_val(software_json, "h2mo", GT_KD, DerivativeGain)
    
    MaxOutput = PID_part_name.attribute_values['TFMAX'].get_value()
    MaxOutput = CheckValue(MaxOutput)
    if json_pidname[-2:] == '_2':
        GT_MAX = json_pidname[:-2] + '_max_2'
    else:   
        GT_MAX = json_pidname + '_max_1'

    MAX.append(MaxOutput)
    json_para_val(software_json, "h2mo", GT_MAX, MaxOutput)
    
    MinOutput = PID_part_name.attribute_values['TFMIN'].get_value()
    MinOutput = CheckValue(MinOutput)
    if json_pidname[-2:] == '_2':
        GT_MIN = json_pidname[:-2] + '_min_2'
    else:   
        GT_MIN = json_pidname + '_min_1' # + str(MinOutput)

    MIN.append(MinOutput)
    json_para_val(software_json, "h2mo", GT_MIN, MinOutput)
    print('-------------')
            
        
#%% part for the FCMO Model 
fcmo_responce = input("Do you want to select the new FCCU.gtsub for the 'FCMO'? Please ansewer in 'y' or 'n'__ ").strip().lower()
if fcmo_responce == 'n':
    FCMO_Model = r"D:\01_MeOH500\03_PID_values\FCCU_FCMO_250624.gtsub" # This must be replaced with Actual FCMO
elif fcmo_responce == 'y':
    FCMO_Model = ChooseFile(".gtsub", message="Select FCMO Model")
else:
    print("Invalid response Please 'y' or 'n'")

data = {}
fcmo_list = ["fcmo1","fcmo2","fcmo3","fcmo4","fcmo5","fcmo6"]
fcmo_doc = app.documents.open_document(FCMO_Model)
FCMO_GT_PID_list = fcmo_doc.parts.find_parts('PIDController') 
for i in range(len(FCMO_GT_PID_list)):
    # get the PID part name 
    PID_part_name = fcmo_doc.objects.get_object(FCMO_GT_PID_list[i].template_name, FCMO_GT_PID_list[i].object_name)
    GT_pidname = FCMO_GT_PID_list[i].object_name
    if 'dummy' in GT_pidname.lower() :
        continue
        
    json_pidname = Find_json_name(json_naming, GT_pidname)
    print(GT_pidname,'-', json_pidname)
    # json_pidname = re.sub(r'[-_][^.]*', '', GT_pidname).lower().replace('-', '_').replace('.', '_') 
    PIDName.append(json_pidname)
    
    #fetching the values of P, I & D
    ProportionalGain = PID_part_name.attribute_values['KP'].get_value()
    ProportionalGain = CheckValue(ProportionalGain)
    GT_KP = json_pidname + '_kp_1'# + str(ProportionalGain)
    for fcmo_name in fcmo_list:
        # data["parameters"][k][GT_KP] = ProportionalGain
        # json_para_val(software_json, "h2mo", GT_MIN, MinOutput)
        json_para_val(software_json, fcmo_name, GT_KP, ProportionalGain)
    KP.append(ProportionalGain)
    
    IntegralGain = PID_part_name.attribute_values['KI'].get_value()
    IntegralGain = CheckValue(IntegralGain)
    GT_KI = json_pidname + '_ki_1'# + str(IntegralGain)
    for fcmo_name in fcmo_list:
        # data["parameters"][k][GT_KI] = IntegralGain
        json_para_val(software_json, fcmo_name, GT_KI, IntegralGain)
    KI.append(IntegralGain)
    
    DerivativeGain = PID_part_name.attribute_values['KD'].get_value()
    DerivativeGain = CheckValue(DerivativeGain)
    GT_KD = json_pidname + '_kd_1'# + str(DerivativeGain)
    for fcmo_name in fcmo_list:
        # data["parameters"][k][GT_KD] = DerivativeGain
        json_para_val(software_json, fcmo_name, GT_KD, DerivativeGain)
    KD.append(DerivativeGain)
    
    MaxOutput = PID_part_name.attribute_values['TFMAX'].get_value()
    MaxOutput = CheckValue(MaxOutput)
    GT_MAX = json_pidname + '_max_1'# + str(MaxOutput)
    for fcmo_name in fcmo_list:
        # data["parameters"][k][GT_MAX] = MaxOutput
        json_para_val(software_json, fcmo_name, GT_MAX, MaxOutput)
    
    MinOutput = PID_part_name.attribute_values['TFMIN'].get_value()
    MinOutput = CheckValue(MinOutput)
    GT_MIN = json_pidname + '_min_1'# + str(MinOutput)
    for fcmo_name in fcmo_list:
        # data["parameters"][k][GT_MIN] = MinOutput
        json_para_val(software_json, fcmo_name, GT_MIN, MinOutput)
    MIN.append(MinOutput)
    print('---------')

#%% exporting part
print(f"{software_json} file is update with actual pid values")
# data_excel = {'PID Name':PIDName, 'KP(Proportional)':KP, 'KI(Inegral)':KI, 'KD(Derivative)':KD, 'Max Output':MAX,'Min Output':MIN}
# # Create a DataFrame
# GT_df = pd.DataFrame(data_excel)

# # Please change the path to save the files
# # Specify the path where you want to save the Excel file
# excel_file_path = r'D:\01_MeOH500\03_PID_values\PIDValue-GT.xlsx'

# # Create the same data in the .json file formate
# json_file_path = r'D:\01_MeOH500\03_PID_values\PIDValue-GT.json'
# with open(json_file_path, 'w') as json_file:
#     json.dump(data, json_file, indent=4)

# print("Here ",{json_file_path},"file is created")

# # Export the DataFrame to Excel
# GT_df.to_excel(excel_file_path, sheet_name = 'GT Values', index=False)


        